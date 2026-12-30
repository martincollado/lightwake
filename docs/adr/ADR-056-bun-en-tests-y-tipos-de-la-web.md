# ADR-056 · Bun para los tests de la web y los tipos del lienzo; la imagen de la web sigue en Node

- **Estado**: propuesto (30 dic 2026).
- **Relacionado**: ADR-017 (stack), ADR-035 (versiones), ADR-041 (CI/CD).

## Contexto y problema

Los tests de `apps/web` y la comprobación de tipos de `packages/canvas-ui` son lo más repetido al trabajar en la web, y la web corre en producción con un límite de 128 MiB. Se midió Bun 1.5.0 como sustituto de Node en cada paso por separado.

## Decisión

Se mueve a Bun 1.5.0, fijado en CI:

- **Tests de la web**: `bun test` en lugar de `node --test`. Los ficheros siguen importando `node:test`, así que volver atrás es cambiar el script.
- **Tipos de `canvas-ui`**: `bun check --no-script` en lugar de `tsc --noEmit`. Encuentra los mismos errores en la prueba con un error puesto a propósito.

No se mueve:

| Pieza | Sigue en | Por qué |
| --- | --- | --- |
| Gestor de paquetes | pnpm | Un solo lockfile y un solo instalador; cambiarlo no era el objetivo. |
| `astro check` | Node | Bun no fue más rápido y usó el doble de memoria (24,4 s y 1737 MB frente a 20,8 s y 905 MB). |
| `astro build` | Node | Ganancia pequeña (3,3 → 2,7 s) y obligaría a meter una segunda cadena de herramientas en la etapa de construcción de la imagen. |
| Build de `canvas-ui` (declaraciones) | `tsc` | Emite ficheros; `bun check` solo comprueba. |
| Tests de `canvas-ui` | vitest | `bun test` fue más lento (7,1-9,1 s frente a 6,5-7,4 s). |
| `apps/clipper`, servicios Python | como estaban | Fuera de alcance. |
| Imagen de la web | `node:26-slim` | No pasó la prueba de memoria (abajo). |

## Cifras

| Paso | Node | Bun |
| --- | --- | --- |
| Tests de la web (1206) | 3,5 s | 1,4 s |
| Tipos de `canvas-ui` | 7,7 s | 0,2 s |
| `/healthz`, contenedor local con 1 CPU | 1011-1333 pet/s | 2437-3125 pet/s |
| Memoria 45 s después de la carga, 1 CPU | 103 MB | 53 MB |

El tiempo de los tests es sin `--isolate`. Con `--isolate`, que es como se ejecutan, y la máquina cargada, fueron 3-4 s frente a 11-14 s de Node.

## La imagen de ejecución: por qué no cambia

Las cifras de `/healthz` no representan una página renderizada en el servidor. Se probaron las dos imágenes como corre el pod (128 MiB sin swap, raíz de solo lectura con `/tmp`, uid 1001, sin capacidades, `no-new-privileges`), con la API y un PostgreSQL desechables, páginas con sesión y la landing, y 20 peticiones a la vez:

| Pasadas de 60 s | Node | Bun |
| --- | --- | --- |
| arm64 nativo, pasadas con reinicio por falta de memoria | 0 de 4 | 2 de 4 (salida 137 en la que se capturó) |
| arm64 nativo, pico de memoria anónima | 81-93 MiB | 103-123 MiB |
| amd64 emulado (Rosetta), una pasada: reinicios / eventos `oom` | 2 / 1 | 8 / 3 |

Las cuatro pasadas de arm64 usan una copia de cada imagen con ficheros nuevos, para que la memoria del binario se cargue al contenedor como en el primer pod de un nodo (en dos se vació además esa caché). Una pasada anterior, también de 60 s y con las imágenes tal cual, no mató a ninguna. La memoria anónima es la que no se puede recuperar.

La máquina estaba muy cargada (carga media de 40 a 190), así que las peticiones por segundo no sirven para comparar. Node tampoco va holgado: toca los 128 MiB en todas las pasadas, en las cuatro pasadas tuvo peticiones fuera de plazo, en tres acabó `unhealthy` y en amd64 emulado también se reinició. La emulación infla la memoria de las dos imágenes. Aun así, en nativo a Bun lo mató la falta de memoria y a Node no, aunque Node casi dejó de responder: la imagen no cambia y el límite no se sube para que quepa. Reabrirlo pide repetir la prueba en una máquina libre, en amd64 nativo, y que Bun quede por debajo de Node.

Además, las dos imágenes no escriben todo igual: el ICU de Bun 1.5.0 es más nuevo y en el renderizado del servidor cambia `CHF` por `Fr.` como símbolo corto y añade decimales a monedas como HUF o COP.

## Consecuencias

- CI y quien desarrolle la web necesitan Node, pnpm y Bun. Las imágenes se siguen construyendo solo con Docker.
- `bun test` no es `node --test`: comparte el proceso entre ficheros (por eso `--isolate`), usa UTC si no se define `TZ` y pone `NODE_ENV=test`, corta cada test a los 5 s (subido a 30 s) y carga `.env` (desactivado con `--no-env-file`).
- `bun check` es un comprobador distinto del `tsc` del repositorio (Bun 1.5.0 declara TypeScript 7.1.2; el repositorio fija `~6.0.3`). El CI no ejecuta el build de `canvas-ui`, así que ya ningún paso pasa ese `tsc` por el paquete: lo que solo él detecte se verá al compilar las declaraciones a mano.
- Para volver atrás se deshace el commit; no hay datos ni imágenes implicados.

## Alternativas descartadas

- **Todo a Bun, también el gestor de paquetes**: más superficie sin ganancia medida donde importa.
- **Subir el límite de memoria de la web**: paga con recursos del clúster una mejora que no hacía falta.
