# SPDX-License-Identifier: AGPL-3.0-or-later
"""Catalogue for the consent and error pages (ADR-021). Spanish and English, same keys."""

DEFAULT_LOCALE = "es"

MESSAGES: dict[str, dict[str, str]] = {
    "es": {
        "consent.title": "Conectar una aplicación",
        "consent.intro": "{client} quiere conectarse a tu espacio.",
        "consent.signed_in_as": "Sesión iniciada como {email}",
        "consent.redirect": "Al terminar volverás a {host}.",
        "consent.scopes": "Podrá:",
        "consent.warning": "Continúa solo si has empezado tú esta conexión.",
        "consent.allow": "Permitir",
        "consent.deny": "Cancelar",
        "scope.lightwake:read": "Leer tus proyectos, planos y lienzos",
        "scope.lightwake:write": "Crear y editar proyectos, planos y lienzos",
        "scope.lightwake:admin": "Administrar el espacio (miembros y claves)",
        "scope.lightwake:capture": "Guardar páginas, imágenes y notas en tus referencias",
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
        "consent.intro": "{client} wants to connect to your workspace.",
        "consent.signed_in_as": "Signed in as {email}",
        "consent.redirect": "When done you will be sent back to {host}.",
        "consent.scopes": "It will be able to:",
        "consent.warning": "Only continue if you started this connection.",
        "consent.allow": "Allow",
        "consent.deny": "Cancel",
        "scope.lightwake:read": "Read your projects, shots and canvases",
        "scope.lightwake:write": "Create and edit projects, shots and canvases",
        "scope.lightwake:admin": "Administer the workspace (members and keys)",
        "scope.lightwake:capture": "Save pages, images and notes to your references",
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
