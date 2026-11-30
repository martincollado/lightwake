# ADR-011 — DaVinci y ffmpeg solo desde un runner local

- **Estado**: aceptado
- **Fecha**: 2026-11-22

**Qué**: el scripting API de Resolve y el ffmpeg sobre medios del SSD **solo funcionan en el Mac**. La app no toca Resolve. Genera un **paquete de exportación**: un manifiesto JSON con planos, tiempos, pistas, cues, segmentos de música, marcadores y referencias a assets. El runner `apps/local` (CLI `lightwake-local`, nombre provisional) lo descarga y ejecuta en el Mac: render de clips, cama de música, nivelado, montaje del timeline y mezcla de referencia.

**Por qué**: es la única forma honesta de hacerlo, y además separa los datos (la app) de la ejecución (el Mac).

**Alternativa considerada**: un worker que monte el timeline. Es imposible: Resolve no corre en el clúster. Generar un `.py` por proyecto para pegarlo a mano se descarta porque vuelve al problema de los scripts copiados.

**Coste aceptado**: hay un componente más que versionar e instalar en el Mac (con `uv tool install`).
