# HUD de telemetría de parapente (reproducible)

No es un template XML: es un **template JSON** (`hud_template.json`, posiciones,
escalas y colores) + un **renderer Python** (`render_hud.py`) que lee un GPX y
genera un overlay transparente `.mov` (qtrle/RGBA) para CapCut.

## Uso en Mac
1. Instala dependencias una vez: `brew install ffmpeg python` y
   `python3 -m pip install Pillow numpy`
2. Genera el overlay de un vuelo:
   `python3 render_hud.py vuelo.gpx overlay.mov`
3. En CapCut: pon `overlay.mov` en la pista superior, alineado con el inicio
   del clip original y a pantalla completa.

## Ajustar el diseño
Edita `hud_template.json` (p. ej. `vario.scale_m_s`, posiciones, colores) y
vuelve a ejecutar. No hace falta tocar el código para cambios de maqueta.

## Datos
Altitud suavizada 3 s; vario = pendiente centrada de 10 s (escala ±3 m/s);
velocidad suelo y rumbo derivados del GPS; reloj en Europe/Madrid.
