# ADR-028 — Originales intactos y derivadas medidas, hechas en el worker

- **Estado**: aceptado (23 nov 2026; Martin aprobó el plan)
- **Fecha**: 2026-11-23
- **Sustituye a**: —
- **Relacionado**: ADR-012 (guía autocontenida), ADR-020, ADR-023, ADR-026

## Contexto y problema

Martin: «super importante para el buen funcionamiento de todo el sistema, tener buenos algoritmos de compresión sin perder calidad en la parte de imágenes, audio, vídeo».

Hoy no hay ninguna cadena de derivadas. Cada medio se sirve tal como se subió:

- **Viñetas:** son PNG de unos 1,8 MB. El lienzo y el móvil las descargan enteras (`GET /v1/assets/{id}`).
- **Guía:** las incrusta en base64 (`guide.py`), y la del corto de referencia pesa **85 MB** de HTML. El worker se quedó sin memoria con 512 Mi; se subió a 2 Gi como apaño (commit 530852b).
- **Audio:** las tomas de voz son WAV de 48 kHz y 24 bits. La música del corto de referencia pesa 99 MB en WAV; para pasar el límite de subida de 50 MB tuvo que entrar como FLAC.
- **Vídeo:** los brutos de rodaje no se suben todavía, pero llegarán con las tomas (fase de montaje).

## Decisión

**1. El original es intocable y es la fuente de verdad.**
- Lo que se sube se guarda tal cual en GCS, con su `sha256`.
- Nada lo recodifica, lo recorta ni lo normaliza. Exportar, el paquete de Resolve y la descarga «original» lo usan siempre.

**2. Las derivadas las hace el worker, de forma asíncrona.**
- Al guardar un asset, el dominio encola `derive_asset` en la misma transacción.
- La petición nunca espera, y la web nunca transcodifica.
- Mientras la derivada no exista, se sirve el original. Es más lento, pero siempre correcto.

**3. Las derivadas se versionan por contenido.**
- Tabla nueva `asset_derivatives`, con estas columnas:
  - `original_asset_id`;
  - `profile`, por ejemplo `img.avif.w640`;
  - `profile_version`;
  - `asset_id` de la derivada, que es un `Asset` más con `origin=derived`;
  - `metrics` en JSON: calidad lograda, parámetros elegidos, bytes, tiempo y pico de memoria.
- La clave en GCS la pone el almacén, como para cualquier asset: va direccionada por el contenido de la derivada. La fila guarda de qué original y de qué versión de perfil sale.
- Si el original o el perfil cambian, la derivada se rehace. Si no cambian, se reutiliza; las de una versión de perfil antigua se pueden purgar.

**4. La calidad se mide, no se adivina.** Nada de una «q fija»: cada derivada busca el parámetro más barato que cumple un umbral de métrica.

| Medio | Derivadas | Codificador | Cómo se elige la calidad |
| --- | --- | --- | --- |
| Imagen | AVIF y, de reserva, WebP; anchos 320, 640, 1280 y 1920 (nunca se agranda) | libvips (libheif con SVT-AV1 o aom; libwebp) | Búsqueda binaria sobre `Q` hasta **SSIMULACRA2 ≥ 80** (web, lienzo) o **≥ 70** (miniaturas de la guía). Butteraugli es la alternativa si SSIMULACRA2 se queda corta en algún tipo de imagen. Se guardan la `Q` y la puntuación |
| Audio | Opus en Ogg/WebM (voz mono 64 kb/s, música y mezcla estéreo 96–128 kb/s) y, de reserva, AAC-LC en M4A donde un cliente no reproduzca Opus | ffmpeg con libopus y el codificador AAC nativo de ffmpeg | Bitrate fijo por tipo, comprobado con comparación A/B ciega sobre material real y con **LUFS y true peak** medidos antes y después. La **normalización de sonoridad (EBU R128, loudnorm en dos pasadas) se aplica solo a la derivada de escucha**; el original no se toca y el LUFS medido se guarda en el asset |
| Vídeo | Proxy H.264 (720p y 1080p, `yuv420p`, `faststart`) para escuchar y montar; AV1 para la web donde convenga; miniaturas y póster, que pasan por la cadena de imagen | ffmpeg con libx264 y SVT-AV1 | CRF por búsqueda hasta **VMAF ≥ 93** (proxy) con libvmaf. HEVC solo si Resolve o un dispositivo lo piden expresamente: más carga de patentes y poco soporte en navegador |

**5. Todos los clientes usan las derivadas.**
- **API:** `GET /v1/assets/{id}?w=640` negocia el formato por la cabecera `Accept` (AVIF, después WebP, después el original). `GET /v1/assets/{id}/derivatives` lista lo que existe.
- **Lienzo y móvil:** `srcset` y `sizes`.
- **MCP:** devuelve la derivada adecuada y su peso, y solo da el original si se pide.
- **La guía sigue siendo un solo fichero** (ADR-012), pero incrusta la derivada **AVIF de 640 px, con unos 40–80 KB por viñeta**, y el audio en Opus. Objetivo: la guía del corto de referencia pasa de 85 MB a **menos de 5 MB**. Si un dispositivo no abre AVIF, el perfil de la guía cambia a WebP con un ajuste.

**6. Dependencias.**
- Siempre en su última versión estable y fijadas, con suma de comprobación en el `Dockerfile` del worker.
- Versiones consultadas el 2026-11-23:
  - libvips 8.18.x (8.19 todavía es candidata);
  - FFmpeg 9.0.x;
  - libjxl 0.13.0, que trae las herramientas de SSIMULACRA2 y butteraugli (publicada el 11 nov 2026).
- **Implementado (23 nov 2026):**
  - libvips 8.18.7 viene de la rueda `pyvips-binary` (LGPL).
  - FFmpeg 9.0.2 es una compilación estática fijada (BtbN `autobuild-2026-11-27-12-42`, GPL).
  - BtbN borra sus autobuilds a las dos semanas y eso rompió el build del worker (7 dic 2026). Desde entonces el worker descarga nuestra copia, la Release `vendor-ffmpeg-<tag>` de este repositorio, con las mismas sumas. Para cambiar de versión se usa `task ffmpeg-mirror TAG=… NAME=…`, que copia los dos ficheros y fija el `Dockerfile`.
  - Las herramientas estáticas de libjxl 0.13.0 son de BSD-3.
  - Las dos últimas tienen sha256 verificado por arquitectura en el `Dockerfile` del worker.
- **La métrica es la herramienta de referencia de libjxl, no el port de Python.** El port puntúa casi igual a 1376 px (0,3 puntos) pero discrepa en tamaños pequeños: pedía Q90 a 320 px donde la referencia acepta Q67. Además gastaba unos 800 MB por comparación y llevó al worker de pro a 1,8 de sus 2 Gi. El port queda solo como reserva donde la herramienta no está instalada (desarrollo, CI).

| Componente | Licencia | ¿Compatible con AGPL-3? |
| --- | --- | --- |
| libvips / pyvips | LGPL-2.1+ / MIT | sí |
| libheif, libwebp, libaom, SVT-AV1, libopus, libvmaf, libjxl | LGPL-3 / BSD | sí |
| FFmpeg (compilación LGPL) + libx264 | LGPL-2.1+ / GPL-2+ | sí: GPL-2+ se combina con AGPL-3 a través de GPL-3. La imagen del worker queda bajo GPL, cosa que ya cumple un proyecto AGPL |
| fdk-aac, codificadores «nonfree» | no libres | **no**: no se usan |

**7. Recursos.**
- Las derivadas van en una cola propia, con concurrencia 1 por worker al principio.
- libvips trabaja por streaming y gasta poca memoria. ffmpeg usa un número de hilos acotado.
- Se miden en pro la CPU y la memoria del worker (VictoriaMetrics) por job y por perfil, y se guardan en `metrics`.
- La guía deja de cargar las viñetas originales en memoria; con eso se espera poder bajar el límite de 2 Gi.

## Alternativas descartadas

- **Pillow o Wand (ImageMagick):** Pillow no trae AVIF sin plugins y carga la imagen entera en memoria. ImageMagick es más lento y tiene un historial de seguridad peor.
- **Transcodificar en la petición o en un CDN:** contradice que nada pese en la petición y añade un servicio de pago (Cloudflare queda descartado por norma).
- **JPEG XL como formato principal de la web:** el soporte en navegadores todavía es parcial. Queda como posible formato de archivo, no de entrega.
- **Q fija por formato:** desperdicia bytes en imágenes simples y pierde calidad en las complejas. Las viñetas dibujadas, con zonas planas y trazos, castigan precisamente eso.

## Cómo se comprueba

- **Banco opcional:** se activa con una variable de entorno, como el de `planos.json` real, y se ejecuta sobre las **34 viñetas y el audio reales del corto de referencia** leídos desde su carpeta. No se copian al repositorio ni a los fixtures; **ningún material privado**. Para cada perfil mide:
  - tamaño;
  - SSIMULACRA2 y butteraugli (imagen);
  - LUFS, true peak y espectro (audio);
  - VMAF (vídeo, cuando lo haya);
  - tiempo y memoria.
- **Tests normales:** usan imágenes y tonos sintéticos generados en el propio test. Comprueban que el original no cambia, que la derivada es idempotente por hash, que se elige el formato según `Accept` y que se respetan los umbrales.
- **Escucha A/B:** Martin la hace a ciegas con dos voces y la música, y decide los bitrates finales de Opus.

## Consecuencias

- **Una migración:** la tabla `asset_derivatives` y el valor `origin=derived`.
- **El worker crece:** su imagen gana libvips, ffmpeg y libjxl (decenas de MB). Su build se separa en una etapa propia.
- **Los assets existentes** se procesan con un job de relleno, idempotente.
- **El paquete de Resolve y las exportaciones** no cambian: siguen usando los originales.
