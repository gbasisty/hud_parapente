#!/usr/bin/env python3
"""Reproducible paragliding HUD overlay renderer.

Usage:
  python3 render_hud.py vuelo.gpx overlay.mov [--template hud_template.json]
                        [--preview-at 210 --preview-out preview.png]

Reads GPX telemetry (e.g. extracted from a GoPro HERO11), renders a
transparent overlay (QuickTime Animation / qtrle, RGBA) for CapCut,
Final Cut, Premiere or DaVinci. Layout comes from the JSON template.
Requires: Python 3.10+, Pillow, numpy, ffmpeg on PATH.
"""
import argparse, datetime, json, math, os, subprocess, sys
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo
import numpy as np
from PIL import Image, ImageDraw, ImageFont

FONT_CANDIDATES = [
    ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
     "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
    ("/System/Library/Fonts/Supplemental/Arial Bold.ttf",
     "/System/Library/Fonts/Supplemental/Arial.ttf"),
    ("/Library/Fonts/Arial Bold.ttf", "/Library/Fonts/Arial.ttf"),
]

def find_fonts():
    for bold, reg in FONT_CANDIDATES:
        if os.path.exists(bold) and os.path.exists(reg):
            return bold, reg
    raise SystemExit("No suitable font found; install DejaVu Sans or Arial.")

def load_gpx(path):
    root = ET.parse(path).getroot(); pts = []
    for e in root.iter():
        if e.tag.rsplit('}', 1)[-1] != 'trkpt':
            continue
        d = {'lat': float(e.get('lat')), 'lon': float(e.get('lon'))}
        for c in e:
            d[c.tag.rsplit('}', 1)[-1]] = c.text
        t = datetime.datetime.fromisoformat(d['time'].replace('Z', '+00:00'))
        pts.append((t, d['lat'], d['lon'], float(d['ele'])))
    pts.sort(); t0 = pts[0][0]
    t = np.array([(p[0]-t0).total_seconds() for p in pts])
    keep = np.concatenate([[True], np.diff(t) > 0])
    return (t0, t[keep], np.array([p[1] for p in pts])[keep],
            np.array([p[2] for p in pts])[keep],
            np.array([p[3] for p in pts])[keep])

def smooth(x, n):
    if n <= 1: return x.copy()
    return np.convolve(np.pad(x, n//2, mode='edge'), np.ones(n)/n,
                       mode='valid')[:len(x)]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('gpx'); ap.add_argument('out')
    ap.add_argument('--template', default=os.path.join(
        os.path.dirname(os.path.abspath(__file__)), 'hud_template.json'))
    ap.add_argument('--preview-at', type=float, default=None)
    ap.add_argument('--preview-out', default=None)
    a = ap.parse_args()
    T = json.load(open(a.template))
    W, H, FPS = T['canvas']['width'], T['canvas']['height'], T['canvas']['fps']
    C = {k: tuple(v) for k, v in T['colors'].items()}
    WHITE, DIM, GREEN, RED, AMBER = C['white'], C['dim'], C['green'], C['red'], C['amber']
    FB, FR = find_fonts()
    def font(s, bold=True): return ImageFont.truetype(FB if bold else FR, s)

    t0, t, lat, lon, alt = load_gpx(a.gpx); dur = t[-1]
    ts = np.arange(0, dur + 1/FPS, 1/FPS)
    lat_i, lon_i = np.interp(ts, t, lat), np.interp(ts, t, lon)
    alt_i = np.interp(ts, t, alt)
    alt_s = smooth(alt_i, int(3*FPS) | 1)
    # cota cero = mediana de los últimos 5 s (aterrizaje), robusto a ruido GPS
    tail_n = max(1, int(5*FPS))
    landing_alt = float(np.median(alt_s[-tail_n:]))
    height = alt_s - landing_alt
    alt_v = smooth(alt_i, int(5*FPS) | 1); lag = int(5*FPS)
    vario = np.zeros_like(alt_v)
    vario[lag:-lag] = (alt_v[2*lag:] - alt_v[:-2*lag]) / (2*lag/FPS)
    vario[:lag] = vario[lag]; vario[-lag:] = vario[-lag-1]
    x = np.radians(lon_i-lon_i[0]) * 6371000 * math.cos(math.radians(lat_i[0]))
    y = np.radians(lat_i-lat_i[0]) * 6371000
    xs, ys = smooth(x, int(FPS) | 1), smooth(y, int(FPS) | 1)
    lag2 = max(1, int(1.5*FPS)); dx, dy = np.zeros_like(xs), np.zeros_like(ys)
    dx[lag2:-lag2] = xs[2*lag2:] - xs[:-2*lag2]
    dy[lag2:-lag2] = ys[2*lag2:] - ys[:-2*lag2]
    dx[:lag2], dx[-lag2:] = dx[lag2], dx[-lag2-1]
    dy[:lag2], dy[-lag2:] = dy[lag2], dy[-lag2-1]
    speed = smooth(np.hypot(dx, dy) / (2*lag2/FPS) * 3.6, int(2*FPS) | 1)
    course = (np.degrees(np.arctan2(dx, dy)) + 360) % 360
    # disparo cronómetro: primera vez que VEL SUELO supera umbral sostenido
    TK = T.get('takeoff', {})
    thr = float(TK.get('speed_kmh', 10))
    hold = int(float(TK.get('hold_s', 3)) * FPS)
    above = speed > thr
    takeoff_i = len(ts) - 1
    run = 0
    for k, ok in enumerate(above):
        run = run + 1 if ok else 0
        if run >= hold:
            takeoff_i = k - hold + 1
            break
    flight_elapsed = np.maximum(0, ts - ts[takeoff_i])
    tz = ZoneInfo(T.get('timezone', 'Europe/Madrid'))
    dirs = ['N','NE','E','SE','S','SO','O','NO']

    P = T['profile']; amin, amax = alt_s.min()-8, alt_s.max()+8
    step = max(1, FPS//2)
    prof_idx = list(range(0, len(ts), step))
    def prof_xy(i):
        return (P['x0'] + ts[i]/dur*(P['x1']-P['x0']),
                P['y1'] - (alt_s[i]-amin)/(amax-amin)*(P['y1']-P['y0']))
    prof_pts = [prof_xy(i) for i in prof_idx]

    # static base
    base = Image.new('RGBA', (W, H), (0,0,0,0)); bd = ImageDraw.Draw(base)
    def st(d, xy, text, f, fill=WHITE, anchor=None):
        d.text((xy[0]+1, xy[1]+1), text, font=f, fill=(0,0,0,170), anchor=anchor)
        d.text(xy, text, font=f, fill=fill, anchor=anchor)
    V = T['vario']; tx, ty0, ty1 = V['x'], V['top'], V['bottom']; mid = (ty0+ty1)//2
    st(bd, (tx+11, ty0-36), 'VARIO GPS', font(20), WHITE, 'mm')
    bd.rounded_rectangle([tx+2, ty0+2, tx+24, ty1+2], 11, fill=(0,0,0,90))
    bd.rounded_rectangle([tx, ty0, tx+22, ty1], 11, fill=(255,255,255,70))
    bd.line([tx-6, mid, tx+28, mid], fill=WHITE, width=3)
    for val in range(V['scale_m_s'], -V['scale_m_s']-1, -1):
        yy = mid - int(val/V['scale_m_s']*(ty1-ty0)/2)
        bd.line([tx+26, yy, tx+38, yy], fill=WHITE, width=2)
        st(bd, (tx+44, yy), f'{val:+d}' if val else '0', font(19), WHITE, 'lm')
    CP = T['compass']; cx, cy, r = CP['center_x'], CP['center_y'], CP['radius']
    st(bd, (cx, cy-r-28), 'RUMBO · GPS', font(20), WHITE, 'mm')
    for off, col in [(2,(0,0,0,140)), (0,(255,255,255,220))]:
        bd.ellipse([cx-r+off, cy-r+off, cx+r+off, cy+r+off], outline=col, width=3)
    for k, lab in enumerate(['N','E','S','O']):
        ang = math.radians(k*90)
        st(bd, (cx+math.sin(ang)*38, cy-math.cos(ang)*38), lab, font(19),
           AMBER if lab == 'N' else WHITE, 'mm')
    st(bd, (P['x0'], P['y0']-46), P['title'], font(20), DIM, 'la')
    st(bd, (P['x0'], P['y0']-24), f"{P['label_start']} {alt_s[0]:.0f} m", font(19, False), WHITE, 'la')
    st(bd, (P['x1'], P['y0']-24), f"{P['label_end']} {alt_s[-1]:.0f} m", font(19, False), WHITE, 'ra')
    bd.line([P['x0'], P['y1'], P['x1'], P['y1']], fill=(255,255,255,90), width=2)
    bd.polygon(prof_pts + [(P['x1'], P['y1']), (P['x0'], P['y1'])],
               fill=(120,180,230,P['area_alpha']))
    bd.line(prof_pts, fill=(255,255,255,130), width=3)
    st(bd, (T['speed']['x'], T['speed']['y']), T['speed'].get('label','VELOCIDAD'), font(21), DIM, 'la')
    st(bd, (T['altitude']['x'], T['altitude']['y']), T['altitude'].get('label','ALTITUD'), font(21), DIM, 'ra')
    HT = T.get('height', None)
    if HT:
        st(bd, (HT['x'], HT['y']), HT.get('label','ALTURA AGL'), font(21), DIM, 'ra')

    def draw(i):
        img = base.copy(); d = ImageDraw.Draw(img)
        now = (t0 + datetime.timedelta(seconds=float(ts[i]))).astimezone(tz)
        st(d, (T['clock']['x'], T['clock']['y']), now.strftime('%H:%M:%S'), font(48))
        if T['clock'].get('show_elapsed'):
            fe = flight_elapsed[i]
            st(d, (T['clock']['x'], T['clock']['y']+56),
               f"T.VUELO {int(fe//60)}:{int(fe%60):02d}", font(28, False))
        if speed[i] > 5:
            ang = math.radians(course[i])
            d.line([cx+1, cy+1, cx+math.sin(ang)*30+1, cy-math.cos(ang)*30+1],
                   fill=(0,0,0,160), width=6)
            d.line([cx, cy, cx+math.sin(ang)*30, cy-math.cos(ang)*30], fill=AMBER, width=5)
            label = f"{course[i]:.0f}° {dirs[int((course[i]+22.5)//45)%8]}"
        else:
            label = '—°'
        d.ellipse([cx-5, cy-5, cx+5, cy+5], fill=WHITE)
        st(d, (cx, cy+r+24), label, font(30), WHITE, 'mm')
        v = vario[i]; vc = max(-V['scale_m_s'], min(V['scale_m_s'], v))
        yv = mid - int(vc/V['scale_m_s']*(ty1-ty0)/2)
        if yv != mid:
            d.rectangle([tx, min(mid,yv), tx+22, max(mid,yv)],
                        fill=GREEN if v >= 0 else RED)
        st(d, (tx+11, ty1+36), f'{v:+.1f}', font(32), GREEN if v >= 0 else RED, 'mm')
        st(d, (T['speed']['x'], T['speed']['y']+28), f'{speed[i]:.0f} km/h', font(44), WHITE, 'la')
        st(d, (T['altitude']['x'], T['altitude']['y']+28), f'{alt_s[i]:.0f} m', font(44), WHITE, 'ra')
        if T.get('height', None):
            HT2 = T['height']
            h = max(0, height[i]) if height[i] > -3 else height[i]
            st(d, (HT2['x'], HT2['y']+28), f'{h:.0f} m', font(44), GREEN, 'ra')
        # elapsed profile coloured by climb/sink
        upto = [j for j in prof_idx if j <= i]
        for a_, b_ in zip(upto, upto[1:]):
            col = GREEN if vario[b_] >= -0.1 else RED
            d.line([prof_xy(a_), prof_xy(b_)], fill=col, width=5)
        px, py = prof_xy(i)
        d.line([px, P['y0']-2, px, P['y1']], fill=AMBER, width=3)
        d.ellipse([px-7, py-7, px+7, py+7], fill=AMBER, outline=WHITE, width=2)
        st(d, (px, py-26), f'{alt_s[i]:.0f} m', font(24), AMBER, 'mm')
        return img

    if a.preview_out:
        i = int((a.preview_at or dur/2) * FPS)
        bg = Image.new('RGBA', (W, H), (70,110,150,255)); bg.alpha_composite(draw(i))
        bg.convert('RGB').save(a.preview_out); print('preview', a.preview_out)

    cmd = ['ffmpeg','-y','-f','rawvideo','-pix_fmt','rgba','-s',f'{W}x{H}',
           '-r',str(FPS),'-i','-','-an','-c:v',T['output']['codec'],
           '-pix_fmt',T['output']['pix_fmt'], a.out]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for i in range(len(ts)):
        proc.stdin.write(draw(i).tobytes())
    proc.stdin.close(); proc.wait()
    print('done', a.out, 'rc', proc.returncode, 'duration', round(dur,1),
          'start', t0.astimezone(tz).isoformat(), 'landing_alt', round(landing_alt,1))
    return proc.returncode

if __name__ == '__main__':
    sys.exit(main())
