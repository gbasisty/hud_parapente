#!/bin/bash
# Instala hud-parapente a nivel sistema (Mac).
# Copia renderer + template a /usr/local/share/hud_parapente
# e instala hud-parapente (+ alias hud_parapente) en /usr/local/bin.
set -e
cd "$(dirname "$0")"

PY=""
for c in "$HOME/venv-gopro/bin/python" "/opt/homebrew/bin/python3" "/usr/local/bin/python3" "/usr/bin/python3"; do
  if [ -x "$c" ]; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then echo "No encuentro python3 con Pillow+numpy" >&2; exit 1; fi
if ! "$PY" -c "import PIL, numpy" 2>/dev/null; then
  echo "Falta Pillow/numpy en $PY. Instala: $PY -m pip install Pillow numpy" >&2
  exit 1
fi
if ! command -v ffmpeg >/dev/null; then echo "Falta ffmpeg: brew install ffmpeg" >&2; exit 1; fi

sudo mkdir -p /usr/local/share/hud_parapente
sudo cp render_hud.py hud_template.json /usr/local/share/hud_parapente/
sudo chmod 644 /usr/local/share/hud_parapente/render_hud.py /usr/local/share/hud_parapente/hud_template.json

sudo tee /usr/local/bin/hud-parapente > /dev/null <<EOS
#!/bin/bash
# HUD parapente - overlay transparente para CapCut
set -e
PY="$PY"
RENDER="/usr/local/share/hud_parapente/render_hud.py"
TEMPLATE="/usr/local/share/hud_parapente/hud_template.json"

show_help() {
cat <<'HELP'
hud-parapente - HUD telemetría parapente para CapCut

Uso:
  hud-parapente vuelo.gpx | vuelo.MP4
  hud-parapente vuelo.gpx salida.mov
  hud-parapente GX010355.MP4
  hud-parapente vuelo.MP4 --preview-at 210 --preview-out /tmp/prev.png --preview-only
    (solo PNG, sin render largo: ideal para probar y para videos grandes)
  hud-parapente vuelo.MP4 --takeoff-at 01:40
    (fuerza el cronómetro en 1:40 del video; si no, autodetecta)
  hud-parapente -h | --help

Qué hace:
  Lee un GPX o un video GoPro (.MP4/.mov con GPS, ej. HERO11; el GPX se
  extrae solo en ~3 s), genera overlay transparente .mov 1920x1080 10fps
  (qtrle/RGBA) con reloj, T.VUELO con disparo por velocidad, vario,
  velocidad, altitud MSL, altura AGL (cero = aterrizaje), rumbo y perfil.
  Sin salida explícita deja video en Escritorio como <nombre>_overlay.mov.

Ejemplos:
  hud-parapente ~/Desktop/GX010355.MP4
    -> ~/Desktop/GX010355_overlay.mov (extrae GPX solo, sin pasos previos)
  hud-parapente ~/Downloads/vuelo.gpx
    -> ~/Desktop/vuelo_overlay.mov
  hud-parapente vuelo.gpx salida.mov
  hud-parapente vuelo.MP4 --preview-at 210 --preview-out /tmp/prev.png

CapCut:
  1. pista V1 video original, pista V2 overlay.mov a pantalla completa
  2. alinear inicio overlay con inicio clip (1s offset aprox GPS)
  3. exportar.

Plantilla:
  /usr/local/share/hud_parapente/hud_template.json
  Edita vario.scale_m_s, takeoff.speed_kmh, posiciones, colores y re-ejecuta.

Datos:
  Alt suavizada 3s, vario pendiente centrada 10s ±3 m/s,
  T.VUELO dispara a 7 km/h x 2s y +30m del despegue, altura AGL cero en aterrizaje,
  velocidad/rumbo GPS, hora Europe/Madrid.
HELP
  echo ""
  echo "--- ayuda renderer ---"
  "\$PY" "\$RENDER" --help || true
}

if [ \$# -lt 1 ] || [ "\$1" = "-h" ] || [ "\$1" = "--help" ] || [ "\$1" = "help" ]; then
  show_help
  exit 0
fi

IN="\$1"; shift
if [ ! -f "\$IN" ]; then echo "No existe: \$IN" >&2; exit 1; fi

GPX="\$IN"
VIDEOF=""
EXTRACTED=""
low=\$(echo "\$IN" | tr '[:upper:]' '[:lower:]')
case "\$low" in
  *.mp4|*.mov)
    EXTRACTED="/tmp/hud_gpx_\$PPID.gpx"
    rm -f "\$EXTRACTED"
    GPX2GPX="\$HOME/venv-gopro/bin/gopro-to-gpx.py"
    if [ ! -x "\$GPX2GPX" ]; then echo "Falta \$GPX2GPX (instala gopro-overlay)" >&2; exit 1; fi
    XLOG="/tmp/hud_gpx_\$PPID.log"; rm -f "\$XLOG"
    "\$GPX2GPX" "\$IN" "\$EXTRACTED" >"\$XLOG" 2>&1 &
    XPID=\$!
    FRAMES='\\|/-'; N=0; T0=\$(date +%s)
    while kill -0 \$XPID 2>/dev/null; do
      N=\$((N+1)); EL=\$((\$(date +%s)-T0))
      printf "\rExtrayendo GPS del video (una vez)... [%c] %ds" "\${FRAMES:\$((N%4)):1}" "\$EL" >&2
      sleep 0.2
    done
    wait \$XPID; XRC=\$?
    printf "\n" >&2
    if [ \$XRC -ne 0 ]; then
      echo "Falló extracción GPS:" >&2; tail -n 5 "\$XLOG" >&2
      rm -f "\$EXTRACTED" "\$XLOG"; exit 1
    fi
    rm -f "\$XLOG"
    if ! grep -q "<trkpt" "\$EXTRACTED"; then
      echo "GPX vacío: el video no trae puntos GPS" >&2
      rm -f "\$EXTRACTED"; exit 1
    fi
    echo "GPS ok." >&2
    GPX="\$EXTRACTED"
    VIDEOF="--video"
    trap 'rm -f "\$EXTRACTED"' EXIT
    ;;
esac

echo "Generando HUD overlay..." >&2

OUT=""
if [ \$# -ge 1 ] && [[ "\$1" == *.mov ]]; then OUT="\$1"; shift; fi
if [ -z "\$OUT" ]; then
  BASE=\$(basename "\$IN"); BASE="\${BASE%.*}"
  OUT="\$HOME/Desktop/\${BASE}_overlay.mov"
fi

if [ -n "\$VIDEOF" ]; then
  exec "\$PY" "\$RENDER" "\$GPX" "\$OUT" --template "\$TEMPLATE" --video "\$IN" "\$@"
else
  exec "\$PY" "\$RENDER" "\$GPX" "\$OUT" --template "\$TEMPLATE" "\$@"
fi
EOS
sudo chmod +x /usr/local/bin/hud-parapente
echo "OK: hud-parapente instalado. Prueba: hud-parapente --help"
