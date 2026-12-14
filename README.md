# HUD de telemetría de parapente (reproducible)

**Template JSON** (`hud_template.json`: posiciones, escalas y colores) + **renderer Python** (`render_hud.py`) que lee un GPX y genera un overlay transparente `.mov` (qtrle/RGBA) para CapCut.

Layout: reloj + `T.VUELO` arriba-izq (disparo por velocidad), vario cinta izq ±3 m/s, `RUMBO · GPS` arriba-der, `VEL SUELO · GPS` abajo-izq, `ALTITUD MSL · GPS` + `ALTURA SOBRE ATERRIZAJE` (cero = aterrizaje) abajo-der, perfil de vuelo abajo-centro (verde sube / rojo baja).

## Uso rápido (sin instalar)

1. Dependencias una vez: `brew install ffmpeg python` y `python3 -m pip install Pillow numpy`
2. Genera el overlay: `python3 render_hud.py vuelo.gpx overlay.mov`
3. Preview: `python3 render_hud.py vuelo.gpx overlay.mov --preview-at 210 --preview-out preview.png`
4. En CapCut: pista V1 video original, pista V2 `overlay.mov` a pantalla completa, alinear inicio (1 s offset aprox GPS).

## Instalación a nivel sistema (Mac)

Deja el comando `hud-parapente` disponible en cualquier Terminal:

```bash
./install.sh
```

Eso copia `render_hud.py` + `hud_template.json` a `/usr/local/share/hud_parapente/` e instala `hud-parapente` (+ alias `hud_parapente`) en `/usr/local/bin`. Requiere `sudo` y Python con Pillow + numpy (usa tu venv si existe, si no el `python3` del sistema).

Uso instalado:

```bash
hud-parapente vuelo.gpx                    # -> ~/Desktop/<nombre>_overlay.mov
hud-parapente GX010355.MP4                 # extrae el GPX solo y genera overlay
hud-parapente vuelo.gpx salida.mov
hud-parapente vuelo.MP4 --preview-at 210 --preview-out preview.png --preview-only
# ^ solo PNG en segundos, sin render largo: ideal para probar y videos grandes
hud-parapente vuelo.MP4 --takeoff-at 01:40
# ^ fuerza el inicio del cronómetro en 1:40; si no se pasa, autodetecta
hud-parapente --help
```

Videos grandes: el render va ~0.8x tiempo real (un vuelo de 30 min tarda
~25 min). Lánzalo en fondo y sigue con lo tuyo; verás `% + ETA + spinner`.
Para iterar diseño usa `--preview-only` (segundos).

## Ajustar el diseño

Edita `hud_template.json` y vuelve a ejecutar. No hace falta tocar código para cambios de maqueta:

* `vario.scale_m_s`, `vario.smoothing_s`, posiciones `x/top/bottom`
* `takeoff.speed_kmh` (defecto 10) y `takeoff.hold_s` (defecto 3): el `T.VUELO` arranca al superar esa velocidad sostenida; en tierra marca `0:00`
* `height`: `ALTURA SOBRE ATERRIZAJE` = altitud suavizada menos mediana de últimos 5 s (aterrizaje)
* `speed`, `altitude`, `compass`, `profile`, `colors`, `clock`, `timezone`, `canvas`, `output`

## Datos

Altitud suavizada 3 s; vario = pendiente centrada de 10 s (escala ±3 m/s); velocidad suelo y rumbo derivados del GPS; cronómetro con disparo por velocidad (7 km/h × 2 s + 30 m del despegue); altura AGL con cero en aterrizaje; reloj en Europe/Madrid.
