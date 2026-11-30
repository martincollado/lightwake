# ADR-005 — Better Auth con SSO y varios proveedores

- **Estado**: aceptado
- **Fecha**: 2026-11-22

**Qué**: Better Auth en Astro con sesiones en PostgreSQL, y la API valida el token de sesión con una consulta SQL. **El esquema de Better Auth lo crea Alembic** (migración 0001), como en Aerset; Better Auth solo lee y escribe. Los proveedores son **configurables por instancia**:

- Google y GitHub.
- **SSO empresarial** por OIDC genérico (Keycloak, Authentik, Okta, Azure AD/Entra) y SAML, con el plugin de SSO de Better Auth *(comprobar en sus docs el soporte exacto de SAML al implementar)*.

> **Actualizado por ADR-046 (28 nov 2026)**: OIDC genérico sigue en la edición Comunidad; SAML y SCIM pasan a Enterprise (`ee/`).
- Enlace mágico por correo, opcional, si la instancia tiene SMTP.

Cómo se entra:

- El **primer usuario** que entra es el propietario.
- Después se entra **por invitación** o por **dominio permitido** (por ejemplo `@outline.global`). El registro abierto está apagado por defecto.
- La instancia de Martin sigue con su lista de permitidos.
- En local, `DEV_AUTH_BYPASS=true`, que nunca se enciende fuera de local.

**Por qué**: un servicio expuesto a internet y autohospedado por otros tiene que encajar en el login de cada equipo.
