# SPDX-License-Identifier: AGPL-3.0-or-later
"""Catalogue for the consent and error pages (ADR-021). Spanish and English, same keys."""

DEFAULT_LOCALE = "es"

MESSAGES: dict[str, dict[str, str]] = {
    "es": {
        "consent.title": "Conectar una aplicación",
        "consent.label": "CONECTAR UNA APLICACIÓN",
        "consent.caption": "CONEXIÓN · MCP",
        "consent.intro": "{client} quiere conectarse a tu espacio",
        "consent.name_note": (
            "El nombre lo indica la propia aplicación. Fíjate en la dirección de retorno."
        ),
        "consent.account": "CUENTA",
        "consent.switch": "Cambiar de cuenta",
        "consent.workspace": "ESPACIO",
        "consent.scopes": "PODRÁ",
        "consent.sensitive": "DELICADO",
        "consent.redirect": "AL TERMINAR VOLVERÁS A",
        "consent.redirect.local": "Este ordenador",
        "consent.redirect.app": "App de Lightwake",
        "consent.redirect.known": "Dirección conocida",
        "consent.redirect.unknown": "Dirección desconocida",
        "consent.redirect.unknown_text": (
            "No es tu ordenador ni una aplicación conocida de Lightwake. "
            "Si no la reconoces, cancela."
        ),
        "consent.warning": "Continúa solo si has empezado tú esta conexión.",
        "consent.allow": "Permitir acceso",
        "consent.deny": "Cancelar",
        "consent.footer": "Puedes quitar el acceso cuando quieras en Cuenta · Conexiones.",
        "role.owner": "Propietario",
        "role.editor": "Editor",
        "role.viewer": "Lector",
        "role.client": "Cliente",
        "scope.lightwake:read": "Ver",
        "scope.lightwake:read.detail": "Tus proyectos, planos, sitios y lienzos",
        "scope.lightwake:write": "Crear y editar",
        "scope.lightwake:write.detail": (
            "Crear, cambiar y borrar planos, sitios, notas, lienzos y material; exportar y "
            "crear enlaces para compartir con clientes. No puede borrar proyectos enteros."
        ),
        "scope.lightwake:admin": "Administrar el espacio",
        "scope.lightwake:admin.detail": (
            "Invitar a personas, gestionar equipos y quién entra en cada proyecto, restaurar "
            "copias y borrar proyectos enteros, sin vuelta atrás. Dalo solo a herramientas en "
            "las que confíes."
        ),
        "scope.lightwake:capture": "Guardar referencias",
        "scope.lightwake:capture.detail": "Páginas, imágenes y notas en tus referencias",
        "scope.lightwake:mobile": (
            "Ver tus espacios, proyectos, planos y sitios\n"
            "Leer, crear, cambiar y borrar las notas del lienzo de tus proyectos (con fotos)\n"
            "Leer, crear y guardar los bocetos de tus proyectos\n"
            "Guardar páginas, imágenes y notas en tus referencias\n"
            "Con tus mismos permisos en cada proyecto. No puede cambiar ajustes, miembros, "
            "facturación ni exportaciones, ni usar la IA, ni borrar proyectos."
        ),
        "error.title": "No se puede continuar",
        "error.invalid_client": "La aplicación no está registrada.",
        "error.invalid_redirect": "La dirección de retorno no coincide con la registrada.",
        "error.not_member": "Tu cuenta no tiene acceso a este espacio.",
        "error.invalid_request": "La solicitud no es válida.",
        "error.csrf": "La solicitud ha caducado. Vuelve a empezar desde la aplicación.",
    },
    "en": {
        "consent.title": "Connect an application",
        "consent.label": "CONNECT AN APPLICATION",
        "consent.caption": "CONNECTION · MCP",
        "consent.intro": "{client} wants to connect to your workspace",
        "consent.name_note": "The name is set by the application itself. Check the return address.",
        "consent.account": "ACCOUNT",
        "consent.switch": "Switch account",
        "consent.workspace": "WORKSPACE",
        "consent.scopes": "IT WILL BE ABLE TO",
        "consent.sensitive": "SENSITIVE",
        "consent.redirect": "WHEN DONE YOU WILL RETURN TO",
        "consent.redirect.local": "This computer",
        "consent.redirect.app": "Lightwake app",
        "consent.redirect.known": "Known address",
        "consent.redirect.unknown": "Unknown address",
        "consent.redirect.unknown_text": (
            "It is not your computer or a known Lightwake application. "
            "If you don't recognise it, cancel."
        ),
        "consent.warning": "Only continue if you started this connection.",
        "consent.allow": "Allow access",
        "consent.deny": "Cancel",
        "consent.footer": "You can remove access at any time in Account · Connections.",
        "role.owner": "Owner",
        "role.editor": "Editor",
        "role.viewer": "Viewer",
        "role.client": "Client",
        "scope.lightwake:read": "View",
        "scope.lightwake:read.detail": "Your projects, shots, sites and canvases",
        "scope.lightwake:write": "Create and edit",
        "scope.lightwake:write.detail": (
            "Create, change and delete shots, sites, notes, canvases and gear; export and create "
            "links to share with clients. It cannot delete whole projects."
        ),
        "scope.lightwake:admin": "Administer the workspace",
        "scope.lightwake:admin.detail": (
            "Invite people, manage teams and who can open each project, restore snapshots and "
            "delete whole projects, with no way back. Only grant this to tools you trust."
        ),
        "scope.lightwake:capture": "Save references",
        "scope.lightwake:capture.detail": "Pages, images and notes to your references",
        "scope.lightwake:mobile": (
            "See your workspaces, projects, shots and sites\n"
            "Read, create, change and delete the canvas notes of your projects (with photos)\n"
            "Read, create and save the sketches of your projects\n"
            "Save pages, images and notes to your references\n"
            "With your own permissions in each project. It cannot change settings, members, "
            "billing or exports, use AI, or delete projects."
        ),
        "error.title": "Cannot continue",
        "error.invalid_client": "The application is not registered.",
        "error.invalid_redirect": "The return address does not match the registered one.",
        "error.not_member": "Your account has no access to this workspace.",
        "error.invalid_request": "The request is not valid.",
        "error.csrf": "The request has expired. Start again from the application.",
    },
}


def pick_locale(*candidates: str | None) -> str:
    """First candidate that names a supported language (`es-ES` counts as `es`)."""
    for raw in candidates:
        for part in (raw or "").split(","):
            code = part.split(";")[0].strip().lower().split("-")[0]
            if code in MESSAGES:
                return code
    return DEFAULT_LOCALE


def t(locale: str, key: str, **values: str) -> str:
    text = MESSAGES.get(locale, MESSAGES[DEFAULT_LOCALE])[key]
    return text.format(**values) if values else text
