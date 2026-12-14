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
  hud-parapente vuelo.gpx
  hud-parapente vuelo.gpx salida.mov
  hud-parapente vuelo.gpx --preview-at 210 --preview-out preview.png
  hud-parapente vuelo.gpx salida.mov --preview-at 60 --preview-out preview.png
  hud-parapente -h | --help

Qué hace:
  Lee GPX (ej. extraído de GoPro HERO11), genera overlay transparente
  .mov 1920x1080 10fps (qtrle/RGBA) con reloj, T.VUELO con disparo por
  velocidad, vario, velocidad, altitud MSL, altura AGL (cero = aterrizaje),
  rumbo y perfil. Sin salida explícita deja video en Escritorio
  como <nombre>_overlay.mov.

Ejemplos:
  hud-parapente ~/Downloads/vuelo.gpx
    -> ~/Desktop/vuelo_overlay.mov
  hud-parapente ~/Downloads/GX010355_1_GPS9.gpx ~/Desktop/mi_vuelo.mov
  hud-parapente vuelo.gpx --preview-at 210 --preview-out /tmp/prev.png

CapCut:
  1. pista V1 video original, pista V2 overlay.mov a pantalla completa
  2. alinear inicio overlay con inicio clip (1s offset aprox GPS)
  3. exportar.

Plantilla:
  /usr/local/share/hud_parapente/hud_template.json
  Edita vario.scale_m_s, takeoff.speed_kmh, posiciones, colores y re-ejecuta.

Datos:
  Alt suavizada 3s, vario pendiente centrada 10s ±3 m/s,
  T.VUELO dispara a 10 km/h x 3s, altura AGL cero en aterrizaje,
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

GPX="\$1"; shift
if [ ! -f "\$GPX" ]; then echo "No existe GPX: \$GPX" >&2; exit 1; fi

OUT=""
if [ \$# -ge 1 ] && [[ "\$1" == *.mov ]]; then OUT="\$1"; shift; fi
if [ -z "\$OUT" ]; then
  BASE=\$(basename "\$GPX"); BASE="\${BASE%.*}"
  OUT="\$HOME/Desktop/\${BASE}_overlay.mov"
fi

exec "\$PY" "\$RENDER" "\$GPX" "\$OUT" --template "\$TEMPLATE" "\$@"
EOS
sudo chmod +x /usr/local/bin/hud-parapente
sudo ln -sf /usr/local/bin/hud-parapente /usr/local/bin/hud_parapente
echo "OK: hud-parapente instalado. Prueba: hud-parapente --help"
