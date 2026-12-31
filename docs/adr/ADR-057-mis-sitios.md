# ADR-057 · Mis sitios: una biblioteca privada de lugares

- **Estado**: propuesto (31 dic 2026)
- **Relacionado**: ADR-002 (un espacio por fila), ADR-036 (borrados), ADR-038 (acceso por proyecto y concurrencia), ADR-055 (datos de una persona)

## Contexto

Una localización es de un solo proyecto, así que la misma casa se volvía a crear en cada uno. Hace falta una biblioteca reutilizable sin cambiar ninguna fila existente ni hacer visible a nadie lo que hoy es de un proyecto.

## Decisión

1. **Tabla `places`**, de un miembro (`owner_member_id`, se va con la membresía). Nombre único por propietario sin distinguir mayúsculas. `setting` (`interior` o `exterior`, por defecto interior) y los mismos datos que una localización. `shared` está reservado y es siempre falso: no hay forma de cambiarlo ni comportamiento que lo lea.
2. **Privado de verdad.** El RLS aísla el espacio; que sea del miembro lo comprueba **cada** consulta del servicio (`services/places.py`). Para cualquier otro, el propietario del espacio incluido, el sitio no existe (mismo `not_found` que un id inventado). Crear, cambiar o borrar un sitio **no escribe en `audit_log` ni emite eventos en vivo**, porque el resto del espacio los lee. Quien no es una persona (la clave de la instancia, el worker) no tiene sitios.
3. **Permisos.** Leer los propios, desde `viewer`; escribir, desde `editor`; usar uno en un plano, `editor` del proyecto.
4. **La localización es una copia** enlazada por `locations.place_id` (`ON DELETE SET NULL`). Cambiar el sitio no cambia proyectos, ni al revés. Todos los miembros del proyecto ven la copia como cualquier localización, **con sus notas y su acceso**. `place_id` no sale nunca: ni en la API, ni en el MCP, ni en el formato de intercambio, ni en `planos.json`. La lista dice solo `place_linked`, verdadero cuando el sitio es de quien pregunta.
5. **Usar un sitio en un plano** (`PUT /v1/projects/{ref}/shots/{code}/place`) es una sola transacción e idempotente: crea el sitio si hace falta (o reutiliza el propio con ese nombre sin tocarlo), reutiliza la localización ya enlazada; si no, la del mismo nombre (a la que solo se le rellena `place_id` si no tenía, sin pisar datos ni `updated_at`); si no, la crea. El enlace con el plano es el de siempre. `replace` con `primary` quita del plano la que era principal en vez de dejarla de plan B. La fila del proyecto se bloquea para que dos llamadas a la vez no creen dos localizaciones.
   Para muchos planos está `PUT /v1/projects/{ref}/shots/place` (hasta 500 códigos, por `place_id`, `location_id` o alta nueva): todo o nada, una sola localización, **una** entrada de auditoría con los códigos (y cuántas localizaciones dejaron de ser principal) y un evento en vivo. La ruta de un plano es la misma operación con un código.
   **Deshacer.** La respuesta del alta en bloque trae `previous` y `current` (los enlaces de los planos que cambiaron, antes y después). `PUT /v1/projects/{ref}/shots/locations` con `items` = `previous` y `expected` = `current` deja esos planos exactamente como estaban, en una transacción y con una entrada de auditoría; si alguno ya no tiene ni lo esperado ni lo pedido, responde 409 `stale` y no toca nada (sin `expected` no se comprueba). El alta (de un plano o en bloque) dice además `created`: si esa llamada copió el sitio al proyecto. El deshacer admite `drop: [id]` y **borra esa copia** en la misma transacción, sin snapshot, solo si quien pide la creó desde un sitio suyo (lo acredita la entrada `location.created`), nadie la ha editado, no está en ningún plano y nada apunta a ella (tarjeta del lienzo, hilo, foto de localización o propuesta pendiente); si no, se queda y la respuesta lo dice en `kept`. Una localización adoptada no se borra nunca, ni el sitio de la biblioteca. La actividad del proyecto conserva la entrada con el nombre del sitio.

   **Quitar el sitio de su último plano.** Al quitarlo de un plano (`DELETE …/locations/{id}/shots/{code}`) o sustituir el principal (`replace`), la copia que quien pide hizo desde un sitio suyo sale también del proyecto si cumple las mismas condiciones que en el deshacer y además sigue igual que el sitio de «Mis sitios», que no se toca. La respuesta la nombra en `dropped_sites`. Deshacer (`PUT …/shots/locations` con `previous` y `current`) la vuelve a copiar con el mismo id; si el sitio se ha editado, renombrado o borrado desde entonces, el deshacer se rechaza entero. Borrar planos o partes, reescribir los sitios de un plano por nombre y restaurar una instantánea no quitan ninguna copia.
6. **`setting` en la localización** es nulo cuando nadie lo ha dicho, que es como quedan las existentes. Si el sitio principal de un plano lo dice, manda sobre lo que se adivina por las palabras (`criteria._is_exterior`). Un sitio interior no avisa de que le faltan coordenadas (hallazgos y plan del día). Nunca se inventan coordenadas; la zona horaria de un alta rápida es la que comparten las localizaciones del proyecto o `Europe/Madrid`.
7. **Lo pendiente** (`services/pending.py`, API y MCP iguales): `no_site` son los planos sin ninguna localización; `no_coords`, los que tienen localizaciones y ninguna es interior ni tiene coordenadas. Un interior tampoco cuenta como falta de coordenadas en la cadena.
8. `public` sigue siendo el **tipo de acceso** del lugar, no compartir.

## Consecuencias

- Borrar un sitio no tiene instantánea: no se va contenido de ningún proyecto, pero el sitio no se recupera.
- Quitar a un miembro del espacio borra sus sitios; las copias en los proyectos se quedan.
- La exportación de datos personales (ADR-055) incluye los sitios.
- Una instantánea restaura el enlace solo si el sitio sigue existiendo.
- Compartir sitios, enlazar a posteriori las localizaciones antiguas y herramientas del MCP para la biblioteca quedan fuera.
