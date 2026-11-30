# ADR-008 — Un modelo y dos vistas; el lienzo no es fuente de verdad

- **Estado**: aceptado
- **Fecha**: 2026-11-22

**Qué**: el lienzo es **una capa de disposición** (tablas `lienzos`, `nodos_lienzo` y `aristas_lienzo`). Un nodo **referencia** una fila del dominio (plano, localización, bloque de voz, parte) o es libre: nota, imagen suelta, enlace o grupo. Mover un nodo no cambia el plano. Editar un plano desde el lienzo llama al mismo servicio que la cadena guiada o el MCP. Una nota libre puede **promoverse** a plano.

**Por qué**: así la cadena guiada, el lienzo, el MCP y las exportaciones leen lo mismo, y Claude puede colocar cosas en el lienzo sin romper nada. Además el modelo sirve a las dos vistas desde la fase 1, aunque el lienzo llegue en la fase 2.

**Alternativa considerada**: guardar el documento del lienzo como fuente de verdad, como hacen tldraw o Excalidraw. Se descarta: el plano acabaría existiendo dos veces.

**Coste aceptado**: hay que sincronizar en la interfaz. Si se borra una fila, sus nodos se borran en cascada. Si se borra un nodo, la fila no se toca.
