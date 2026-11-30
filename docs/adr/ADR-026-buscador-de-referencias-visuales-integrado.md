# ADR-026 — Buscador de referencias visuales integrado

- **Estado**: propuesto (Openverse retirado el 2026-11-25, ver «Enmienda»)
- **Fecha**: 2026-11-22

## Enmienda 2026-11-25: Openverse retirado

El dueño decidió **quitar Openverse** como proveedor. Su API (`api.openverse.org`) está detrás de un muro anti-bots de Cloudflare que bloquea el centro de datos donde corre ahora la app: la búsqueda salía siempre `blocked` y no había forma legítima de saltarlo (no se evade un muro anti-bots). Quedan Wikimedia Commons (sin clave), Pexels y Unsplash (claves del espacio) y la biblioteca propia; el proveedor por defecto de la API para búsqueda remota es `wikimedia`. Pedir `provider=openverse` a la API o al MCP responde ahora como cualquier proveedor desconocido (422, «unknown provider»). Se mantiene la detección genérica de «bloqueado» (`ProviderBlockedError`, estado `blocked`), que puede proteger a otros proveedores, con el texto genérico y el nombre del proveedor.

**Las referencias ya guardadas desde Openverse siguen igual.** Una referencia guardada es una fila de biblioteca (`Reference` + `Asset`): la fuente va en `Reference.source`, la atribución y la licencia en la nota y en `Asset.license`, y el proveedor solo queda como etiqueta de texto (`openverse`). Ninguna de esas lecturas pasa por el adaptador, así que se listan y se buscan en la biblioteca con su fuente, licencia y atribución. No hay migración. Lo que sigue describe el diseño original; donde dice Openverse, léase como retirado.

## Qué

Además de generar imágenes con IA, la plataforma trae un **buscador de referencias visuales** (planos, luz, sitios, paletas) dentro de la pantalla de referencias (E28). Busca en varios proveedores a la vez detrás de una sola interfaz (`lightwake_domain/references/`), enseña miniaturas con autor y licencia, y permite **guardar** un resultado en la biblioteca del espacio o **en un plano** concreto. Desde la hoja de un plano hay un enlace «Buscar referencias» que abre el buscador con la consulta rellenada a partir de lo que el plano pide (qué, luz, sitio).

Proveedores, todos detrás de un adaptador con la misma firma (`search`, `get`):

| Proveedor | Clave | Licencia | Qué se guarda |
|---|---|---|---|
| Openverse | no hace falta para el uso básico | CC y dominio público, por obra | copia de la miniatura que sirve Openverse |
| Wikimedia Commons | no | por fichero (`extmetadata`) | copia de la versión reducida (1600 px), de `upload.wikimedia.org` o, desde 2026, de `thumb.wikimedia.org` |
| Pexels | clave gratuita, por espacio | Licencia Pexels | copia (`large2x`) |
| Unsplash | clave gratuita (Access Key), por espacio | Licencia Unsplash | **solo enlace y miniatura** (sin copia) |
| Biblioteca propia | no | la que ya tengan | no se copia nada, solo se etiqueta |

Cada resultado lleva siempre **fuente, autor, licencia, URL de la licencia y página original**, más un texto de atribución listo para copiar. Nada de esto se publica jamás: la biblioteca es del espacio (ADR-024, reglas del proyecto).

## Por qué

Una referencia buena en un rodaje se encuentra mirando, no describiendo con palabras para que una IA la invente. Hoy la biblioteca se llena subiendo capturas a mano. Buscar dentro de la plataforma, con la licencia a la vista, ahorra el viaje a otra pestaña y evita guardar imágenes cuyo uso no se sabe. Los cuatro proveedores tienen API gratuita y publican la licencia por obra.

## Decisión

1. **Un adaptador por proveedor** con un modelo de resultado normalizado (`ReferenceResult`) y una normalización de licencias (`cc-by`, `cc-by-sa`, `cc0`, `pdm`, `pexels`, `unsplash`, `other`, con su nombre y su URL). Lo que no se reconoce queda como `other` con el texto original, nunca se inventa.
2. **Red solo por `Transport` inyectado** (`lightwake_domain/ai/transport.py`), como los generadores de IA. Detrás de un ajuste de instancia `references_network_enabled`, **apagado por defecto** (dev y tests). Apagado, el buscador no falla: dice «sin conexión» por proveedor y no hace ninguna petición. La biblioteca propia busca siempre.
3. **Claves por espacio** (ADR-024): `pexels` y `unsplash` se añaden a `provider_keys.PROVIDERS`, cifradas como las demás. Openverse y Wikimedia no necesitan clave. La web solo activa los proveedores disponibles; un proveedor con clave pero sin ella guardada sale deshabilitado con su motivo.
4. **Guardar** (`save_result`) vuelve a pedir el resultado al proveedor por `provider` + `id`; **nunca se descarga una URL que mande el navegador**. La descarga solo acepta `https` y los servidores de cada proveedor (`api.openverse.org`, `upload.wikimedia.org` y `thumb.wikimedia.org`, `images.pexels.com`), con como mucho 3 redirecciones dentro de esa lista. Se comprueba por los primeros bytes que es PNG, JPEG o WebP. Guarda con `media.store_asset` (`kind=reference`) y `media.add_reference`; la licencia y la atribución van en `Asset.license` y en la nota, y la página original en `Reference.source`. Guardar dos veces el mismo resultado no duplica: reutiliza la referencia y le añade las etiquetas.
5. **Lo que se almacena y lo que se enlaza** sigue lo que dice cada proveedor:
   - Openverse y Wikimedia: licencias abiertas que permiten copiar con atribución; se guarda una copia reducida (la miniatura de Openverse, no el original, que vive en un servidor ajeno y arbitrario; Commons a 1600 px).
   - Pexels: su licencia permite descargar y copiar; la API exige un enlace visible a Pexels y créditos al fotógrafo. Se guarda copia y se enseña «Foto de X en Pexels» con enlace.
   - **Unsplash: no se guarda copia.** Las directrices de su API obligan a usar siempre las URL que devuelve (hotlinking), a acreditar al fotógrafo y a la plataforma con enlaces con `utm_source`/`utm_medium`, y a avisar al endpoint `download_location` cuando el usuario «descarga» o añade la imagen. No dicen nada sobre almacenar copias, así que se toma la lectura prudente: la referencia guarda un `Asset` de almacenamiento `external` cuya clave es la URL `regular` de Unsplash, y al guardar se llama a `download_location`. Si Unsplash retira la foto, la referencia se queda sin imagen y se muestra el enlace.
6. **Buscar por plano**: la consulta se rellena en la web con lo que el plano tiene (qué, luz, sitio). **No existe un vínculo plano↔referencia en el modelo** (`Reference` es de espacio, sin `shot_id`), así que «Guardar en el plano» etiqueta la referencia con `shot:<código>` (y `project:<slug>` si se conoce), sin migración. Los códigos se repiten entre proyectos, de ahí la segunda etiqueta; si más adelante hace falta un vínculo real, será otro ADR con migración.
7. **API**: `GET /v1/references/search`, `GET /v1/references/search/providers`, `POST /v1/references/search/save`, en un fichero de rutas propio, con `problem+json`. Una respuesta 429 del proveedor sale como 429, sin reintentos automáticos.
8. **Las miniaturas se cargan desde el navegador** directamente desde las CDN de los proveedores. La web no define hoy ninguna política CSP; si se añade, hay que permitir en `img-src` `api.openverse.org`, `upload.wikimedia.org`, `thumb.wikimedia.org`, `images.pexels.com` e `images.unsplash.com`, y las miniaturas de Openverse pueden venir de cualquiera de sus servidores, por eso el buscador usa solo el endpoint de miniaturas de Openverse.

## Descartado

- **Descargar el original de Openverse**: apunta a servidores arbitrarios (Flickr, museos…). Abre una puerta de SSRF y un descargador de ficheros ajenos. Se usa su endpoint de miniaturas.
- **Google Imágenes, Pinterest y similares**: sin API pública o con términos que prohíben copiar. Nada de «scraping».
- **Aceptar la URL de la imagen desde el navegador al guardar**: SSRF. Se vuelve a pedir al proveedor por id.
- **Guardar copia de Unsplash «porque su licencia lo permite»**: sus condiciones de API mandan hotlinking; se hace lo prudente hasta confirmar.
- **Una migración con tabla de vínculos plano↔referencia**: más de lo que pide la función; la etiqueta basta de momento.
- **Resolver DNS en el dominio**: el dominio no tiene cliente HTTP ni resolución propia; la lista de servidores permitidos cubre el riesgo sin ella.

## Consecuencias

- Un adaptador nuevo es una clase y una entrada en el registro; la web y el API no cambian.
- Los límites de cada proveedor se heredan: Openverse anónimo está muy limitado (ver «No verificado»), Pexels da 200 peticiones por hora y 20 000 al mes, Unsplash tiene su propio límite (ver «No verificado»). Se muestra «límite alcanzado» y no se reintenta.
- Un activo `external` solo sirve a la biblioteca de referencias: usarlo como viñeta de un plano fallaría. La ruta de activos responde 307 a la URL de Unsplash y el proxy de la web reenvía la cabecera `Location` sin seguirla, de modo que es el navegador quien carga la imagen (hotlinking de verdad). Ese camino no pasa por `references_network_enabled`: quien llega a Unsplash es el navegador, no la instancia.
- Guardar copias de Openverse, Wikimedia y Pexels es una decisión de licencia del propietario: la plataforma guarda autor y licencia para que se sepa qué se puede hacer con cada una (por ejemplo, `CC BY-NC` o `CC BY-ND` salen avisadas). Las referencias no se publican.
- El agente de usuario de las peticiones es genérico (`lightwake/0.1`); Wikimedia pide un contacto, y una instancia pública debe poner el suyo con `REFERENCES_USER_AGENT`.
- **El MCP usa el mismo servicio** que la web (`search_references`, `save_reference_result`, `reference_providers`): mismo transporte httpx (`lightwake_domain.ai.httpx_transport`), mismo interruptor `REFERENCES_NETWORK_ENABLED` (apagado por defecto), mismas claves del espacio descifradas con `SECRETS_KEY` y misma copia con derivadas. El MCP no filtra por licencia, igual que la web: devuelve la licencia y `restricted` (`CC BY-NC`, `CC BY-ND`) para que se avise.

## No verificado

- **Límites anónimos de Openverse**: fuentes secundarias hablan de 20 peticiones por minuto y 200 al día, y de un tope de `page_size` en anónimo (se usa 20). No se pudo contrastar con su documentación oficial (https://api.openverse.org/v1/, https://docs.openverse.org/). Si se queda corto, se registra una aplicación para un token OAuth2 (no implementado).
- **Normas de Pexels sobre almacenar y hotlinkar**: la documentación (https://www.pexels.com/api/documentation/) y los términos no lo dicen de forma explícita; sí exigen enlace visible a Pexels y créditos, y prohíben copiar en bloque. Aquí se guarda una copia por referencia elegida a mano, nunca en bloque.
- **Normas de Unsplash sobre almacenar**: las directrices (https://help.unsplash.com/en/articles/2511245-unsplash-api-guidelines) y los términos (https://unsplash.com/api-terms) no tratan las copias; obligan al hotlinking, a la atribución y al aviso de descarga. Falta confirmar si guardar copia local de una referencia privada es aceptable.
- **Límites de Unsplash en modo demostración**: no se han consultado; los fija su documentación (https://unsplash.com/documentation) y habrá que leerla antes de un uso intensivo.
- **Aviso de descarga de Unsplash**: se avisa a `download_location` al guardar y, si falla, se guarda igual (queda en el registro). No se ha comprobado que Unsplash lo dé por válido.
- **Proxy de la web y redirección 307**: está escrito y revisado, pero no probado en un navegador.
- **Política de agente de usuario de Wikimedia** (https://www.mediawiki.org/wiki/API:Etiquette): pide un contacto; no se ha probado con un contacto real.
- **Ninguna llamada real a los cuatro proveedores** (los tests usan respuestas escritas a mano). Los campos de cada respuesta salen de la documentación y de la memoria, y habrá que contrastarlos con una llamada real con la red encendida.
- **Interfaz en el navegador**: no se ha podido arrancar el servidor de desarrollo ni probar visualmente.
