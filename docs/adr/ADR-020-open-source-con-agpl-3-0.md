# ADR-020 — Open source con AGPL-3.0

- **Estado**: aceptado
- **Fecha**: 2026-11-22

**Qué**: el repositorio será público con licencia **AGPL-3.0**. Lleva `LICENSE`, `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, cabeceras SPDX en el código, plantillas de issues y una política de versiones (SemVer, con cambios de esquema anunciados).

**Por qué**: cualquiera puede usarlo y autohospedarlo, pero quien lo ofrezca como servicio tiene que publicar sus cambios. Es el modelo de Plausible, Cal.com o Immich.

**Reglas que trae**:

- Nada de secretos, rutas personales ni datos privados en el repositorio.
- Ninguna dependencia con licencia incompatible con la AGPL. Se revisa con el techo de dependencias (Aerset ADR-022). tldraw queda doblemente fuera.
- Telemetría: ninguna por defecto.
- Los proveedores de IA son adaptadores enchufables: no hay un único proveedor obligatorio.
- **El repositorio se publica cuando haya nombre, marca comprobada y fase 1 estable.** Hasta entonces sigue local.

**Coste aceptado**: hay que cuidar la documentación pública, en inglés, y revisar cada dependencia.
