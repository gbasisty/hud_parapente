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
import argparse, datetime, json, math, os, subprocess, sys, time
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
    pts.sort()
    # 1) fuera puntos sin lock GPS (0,0 que mete la GoPro antes de fijar)
    pts = [p for p in pts if not (p[1] == 0 and p[2] == 0)]
    if not pts:
        raise SystemExit("GPX sin puntos válidos (todo lat=0,lon=0: sin lock GPS)")
    # 2) corta saltos temporales irreales (reloj GoPro en 2021 antes del lock):
    #    parte por gaps >5 min y quédate con el segmento más largo
    segs = [[pts[0]]]
    for p in pts[1:]:
        if (p[0] - segs[-1][-1][0]).total_seconds() > 300:
            segs.append([])
        segs[-1].append(p)
    pts = max(segs, key=len)
    # 3) fuera outliers de posición (clusters a km por fix malo):
    #    2 pasadas, cae lo que esté a >20 km de la mediana del track
    for _ in range(2):
        if len(pts) < 3:
            break
        mlat = float(np.median([p[1] for p in pts]))
        mlon = float(np.median([p[2] for p in pts]))
        c = math.cos(math.radians(mlat))
        pts = [p for p in pts if 6371000 * math.sqrt(
            math.radians(p[1] - mlat) ** 2
            + (math.radians(p[2] - mlon) * c) ** 2) < 20000]
    # 4) quita glitches: puntos que implican >150 km/h, 3 pasadas
    for _ in range(3):
        if len(pts) < 3:
            break
        keep = [True] * len(pts)
        for j in range(1, len(pts)):
            dt = (pts[j][0] - pts[j - 1][0]).total_seconds()
            if dt <= 0:
                keep[j] = False
                continue
            dlat = math.radians(pts[j][1] - pts[j - 1][1])
            dlon = math.radians(pts[j][2] - pts[j - 1][2])
            mlat = math.radians((pts[j][1] + pts[j - 1][1]) / 2)
            dist = 6371000 * math.sqrt(dlat * dlat + (dlon * math.cos(mlat)) ** 2)
            if dist / dt > 41.7:  # 150 km/h: imposible en parapente
                keep[j] = False
        pts = [p for p, k in zip(pts, keep) if k]
    if len(pts) < 10:
        raise SystemExit("GPX sin puntos suficientes tras filtrar glitches GPS")
    t0 = pts[0][0]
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
    ap.add_argument('--preview-only', action='store_true',
                    help='solo genera el preview PNG, sin renderizar el .mov')
    ap.add_argument('--video', default=None,
                    help='MP4 original: el overlay sale con su misma duración; '
                         'donde no hay GPS (p.ej. inicio sin lock) rellena hacia '
                         'atrás con el primer valor GPS disponible')
    ap.add_argument('--takeoff-at', default=None,
                    help='fuerza inicio del cronómetro en MM:SS (o segundos) '
                         'del video; si no se pasa, se autodetecta')
    a = ap.parse_args()
    T = json.load(open(a.template))
    W, H, FPS = T['canvas']['width'], T['canvas']['height'], T['canvas']['fps']
    C = {k: tuple(v) for k, v in T['colors'].items()}
    WHITE, DIM, GREEN, RED, AMBER = C['white'], C['dim'], C['green'], C['red'], C['amber']
    FB, FR = find_fonts()
    def font(s, bold=True): return ImageFont.truetype(FB if bold else FR, s)

    t0, t, lat, lon, alt = load_gpx(a.gpx); dur = t[-1]
    sys.stderr.write(f"GPX: {len(t)} puntos, {dur:.0f}s de vuelo.\n")
    offset = 0.0
    video_t0 = t0  # base del reloj: hora del video si hay --video, si no del GPX
    if a.video:
        try:
            pr = subprocess.run(['ffprobe', '-v', 'error',
                                 '-show_entries', 'format=duration:stream_tags=creation_time',
                                 '-of', 'default=noprint_wrappers=1', a.video],
                                capture_output=True, text=True, check=True).stdout
            vdur = vctime = None
            for line in pr.splitlines():
                if '=' not in line:
                    continue
                k, v = line.rsplit('=', 1)
                k, v = k.strip(), v.strip()
                if k == 'duration' and vdur is None:
                    vdur = float(v)
                elif 'creation_time' in k and not vctime:
                    vctime = v
            if vdur and vctime:
                vstart = datetime.datetime.fromisoformat(vctime.replace('Z', '+00:00'))
                video_t0 = vstart
                offset = (t0 - vstart).total_seconds()
                dur = vdur
                sys.stderr.write(f"Video: {vdur:.1f}s, GPS arranca a +{offset:.0f}s "
                                   f"(relleno congelado hacia atrás).\n")
            else:
                sys.stderr.write("Video sin creation_time: sin relleno.\n")
        except Exception as e:
            sys.stderr.write(f"No se pudo leer el video ({e}): sin relleno.\n")
    sys.stderr.flush()
    ts = np.arange(0, dur + 1/FPS, 1/FPS)
    # interp con clamp en bordes: antes del primer fix repite el primer valor
    lat_i = np.interp(ts - offset, t, lat)
    lon_i = np.interp(ts - offset, t, lon)
    alt_i = np.interp(ts - offset, t, alt)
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
    # disparo cronómetro: VEL SUELO > umbral sostenida
    TK = T.get('takeoff', {})
    thr = float(TK.get('speed_kmh', 7))
    hold = int(float(TK.get('hold_s', 2)) * FPS)
    above = np.asarray(speed > thr).ravel()
    takeoff_i = len(ts) - 1
    if a.takeoff_at:
        s = a.takeoff_at.strip()
        if ':' in s:
            mm, ss = s.split(':', 1)
            tsec = int(mm) * 60 + float(ss)
        else:
            tsec = float(s)
        takeoff_i = int(np.clip(round(tsec * FPS), 0, len(ts) - 1))
        sys.stderr.write(f"Despegue manual en {ts[takeoff_i]:.0f}s (--takeoff-at).\n")
    else:
        idx = np.flatnonzero(above)
        if idx.size:
            breaks = np.flatnonzero(np.diff(idx) > 1)
            starts = np.concatenate(([idx[0]], idx[breaks + 1]))
            ends = np.concatenate((idx[breaks], [idx[-1]]))
            ok = starts[(ends - starts + 1) >= hold]
            if ok.size:
                takeoff_i = int(ok[0])
        sys.stderr.write(f"Despegue detectado en {ts[takeoff_i]:.0f}s "
                         f"(>{thr:.0f} km/h x {TK.get('hold_s', 3)}s).\n")
    flight_elapsed = np.maximum(0, ts - ts[takeoff_i])
    sys.stderr.flush()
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
    st(bd, (cx, cy-r-28), 'RUMBO', font(20), WHITE, 'mm')
    for off, col in [(2,(0,0,0,140)), (0,(255,255,255,220))]:
        bd.ellipse([cx-r+off, cy-r+off, cx+r+off, cy+r+off], outline=col, width=3)
    # avioncito fijo hacia arriba (línea de fe); la rosa gira debajo
    _plane = [
        [(cx-3.5, cy+14), (cx+3.5, cy+14), (cx+3.5, cy-10), (cx, cy-15), (cx-3.5, cy-10)],
        [(cx-3, cy-1), (cx-23, cy+7), (cx-23, cy+10), (cx-3, cy+4)],
        [(cx+3, cy-1), (cx+23, cy+7), (cx+23, cy+10), (cx+3, cy+4)],
        [(cx-2, cy+9), (cx-10, cy+13), (cx-10, cy+15), (cx-2, cy+12)],
        [(cx+2, cy+9), (cx+10, cy+13), (cx+10, cy+15), (cx+2, cy+12)],
    ]
    for _dx, _dy, _fill in ((1, 1, (0, 0, 0, 160)), (0, 0, WHITE)):
        for _poly in _plane:
            bd.polygon([(_x + _dx, _y + _dy) for _x, _y in _poly], fill=_fill)
    bd.ellipse([cx-5, cy-5, cx+5, cy+5], fill=WHITE)
    last_course = [0.0]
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
        now = (video_t0 + datetime.timedelta(seconds=float(ts[i]))).astimezone(tz)
        st(d, (T['clock']['x'], T['clock']['y']), now.strftime('%H:%M:%S'), font(48))
        if T['clock'].get('show_elapsed'):
            fe = flight_elapsed[i]
            st(d, (T['clock']['x'], T['clock']['y']+56),
               f"T.VUELO {int(fe//60)}:{int(fe%60):02d}", font(28, False))
        # rosa tipo compás marino: aguja fija arriba, gira la rosa;
        # el texto numérico de abajo no cambia
        if speed[i] > 5:
            last_course[0] = float(course[i])
            label = f"{course[i]:.0f}° {dirs[int((course[i]+22.5)//45)%8]}"
        else:
            label = '—°'
        lc = last_course[0]
        for k, lab in enumerate(['N','E','S','O']):
            ang = math.radians(k*90 - lc)
            d.text((cx+math.sin(ang)*38+1, cy-math.cos(ang)*38+1), lab,
                   font=font(19), fill=(0,0,0,170), anchor='mm')
            d.text((cx+math.sin(ang)*38, cy-math.cos(ang)*38), lab,
                   font=font(19), fill=AMBER if lab == 'N' else WHITE, anchor='mm')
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
        # cartel de despegue: 3 s desde el instante real de despegue
        if ts[takeoff_i] <= ts[i] < ts[takeoff_i] + 3:
            st(d, ((P['x0'] + P['x1']) // 2, P['y0'] - 80),
               '¡DESPEGADO!', font(54), GREEN, 'mm')
        return img

    if a.preview_out:
        i = int((a.preview_at or dur/2) * FPS)
        bg = Image.new('RGBA', (W, H), (70,110,150,255)); bg.alpha_composite(draw(i))
        bg.convert('RGB').save(a.preview_out); print('preview', a.preview_out)
        if a.preview_only:
            print('preview-only: salto el render del .mov')
            return 0

    cmd = ['ffmpeg','-y','-f','rawvideo','-pix_fmt','rgba','-s',f'{W}x{H}',
           '-r',str(FPS),'-i','-','-an','-c:v',T['output']['codec'],
           '-pix_fmt',T['output']['pix_fmt'], a.out]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    total = len(ts)
    t_start = time.time()
    spin = '\\|/-'
    tick = 0
    step = max(1, total // 200)  # ~200 actualizaciones
    for n, i in enumerate(range(total)):
        proc.stdin.write(draw(i).tobytes())
        if (n + 1) % step == 0 or n + 1 == total:
            tick += 1
            el = time.time() - t_start
            pct = (n + 1) / total * 100
            rate = (n + 1) / el if el > 0 else 0
            eta = (total - (n + 1)) / rate if rate > 0 else 0
            sys.stderr.write(
                f"\r[{spin[tick % 4]}] {pct:5.1f}% "
                f"ETA {int(eta // 60)}:{int(eta % 60):02d}")
            sys.stderr.flush()
    sys.stderr.write("\n")
    proc.stdin.close(); proc.wait()
    print('done', a.out, 'rc', proc.returncode, 'duration', round(dur,1),
          'start', t0.astimezone(tz).isoformat(), 'landing_alt', round(landing_alt,1))
    return proc.returncode

if __name__ == '__main__':
    sys.exit(main())
