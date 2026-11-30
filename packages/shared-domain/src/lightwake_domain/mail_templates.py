# SPDX-License-Identifier: AGPL-3.0-or-later
"""The emails Lightwake sends (collaboration, ADR-038): plain text plus a small HTML twin, in the
recipient's language (Spanish or English).

Rules, on purpose: no tracking pixel, no remote image, no script, inline styles only; every
interpolated value is escaped for HTML and stripped of control characters; a comment is quoted
only as a short excerpt (`EXCERPT_CHARS`), whatever the project's privacy; a cost appears only in
an approval request (which only owners receive). The footer says why the mail arrived and where to
change it (Ajustes → Notificaciones); an invitation says who invited and that it can be ignored.
"""

from dataclasses import dataclass
from html import escape
import re
from typing import Any
from urllib.parse import quote

EXCERPT_CHARS = 140
LANGUAGES = ("es", "en")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_SPACE = re.compile(r"\s+")


@dataclass(frozen=True)
class Rendered:
    subject: str
    text: str
    html: str


def pick_language(*candidates: str | None) -> str:
    """The first candidate that is a supported language (`es-ES` counts as `es`), else Spanish."""
    for raw in candidates:
        code = (raw or "").lower().split("-", 1)[0]
        if code in LANGUAGES:
            return code
    return "es"


def clean(value: Any, limit: int | None = None) -> str:
    """One line, no control characters, optionally cut at `limit` characters with an ellipsis."""
    out = _SPACE.sub(" ", _CONTROL.sub("", str(value if value is not None else ""))).strip()
    if limit is not None and len(out) > limit:
        out = out[: limit - 1].rstrip() + "…"
    return out


COPY: dict[str, dict[str, Any]] = {
    "es": {
        "hello": "Hola {name},",
        "hello_plain": "Hola,",
        "open": "Abrir en Lightwake",
        "why": (
            "Recibes este correo porque activaste el aviso por correo de «{kind}» en "
            "Lightwake. Puedes cambiarlo en Ajustes → Notificaciones"
        ),
        "why_link": "Ajustes → Notificaciones",
        "someone": "Alguien",
        "kinds": {
            "mention": "Menciones",
            "reply": "Respuestas",
            "approval_request": "Peticiones de aprobación",
            "approval_result": "Resultado de una aprobación",
            "access_granted": "Acceso a un proyecto",
            "proposal_accepted": "Propuestas aceptadas",
        },
        "roles": {
            "editor": "editor",
            "viewer": "lector",
            "client": "cliente",
            "owner": "propietario",
        },
        "subject": {
            "mention": "{by} te ha mencionado en «{project}»",
            "reply": "{by} ha contestado en «{project}»",
            "approval_request": "{by} pide aprobar un gasto en «{project}»",
            "approval_result_approved": "Tu gasto ha sido aprobado",
            "approval_result_rejected": "Tu gasto ha sido rechazado",
            "access_granted": "Ya tienes acceso a «{project}»",
            "proposal_accepted": "{by} ha aceptado tu propuesta en «{project}»",
        },
        "body": {
            "mention": "{by} te ha mencionado en un comentario de «{project}» ({label}):",
            "reply": "{by} ha contestado en un hilo de «{project}» ({label}):",
            "approval_request": (
                "{by} pide que apruebes un gasto de {cost} {unit} en «{project}»: {what}. "
                "No se gasta nada hasta que lo apruebes."
            ),
            "approval_result_approved": "El propietario ha aprobado el gasto «{what}».",
            "approval_result_rejected": "El propietario ha rechazado el gasto «{what}».",
            "access_granted": "Tienes acceso a «{project}» como {role}.",
            "proposal_accepted": "{by} ha aceptado tu propuesta en «{project}» ({applied} cambios): {summary}",
        },
        "invite_subject": "{inviter} te invita a {workspace} en Lightwake",
        "invite_body": "{inviter} te ha invitado a {workspace} en Lightwake como {role}.",
        "invite_project": "Tendrás acceso al proyecto «{project}».",
        "invite_cta": "Aceptar la invitación",
        "invite_expires": "La invitación caduca el {date}.",
        "invite_why": (
            "Recibes este correo porque {inviter} escribió tu dirección al invitarte. Si no lo "
            "esperabas, ignóralo: sin abrir el enlace no pasa nada"
        ),
        "invite_link_label": "Enlace de la invitación:",
    },
    "en": {
        "hello": "Hi {name},",
        "hello_plain": "Hi,",
        "open": "Open in Lightwake",
        "why": (
            "You get this email because you turned on email alerts for “{kind}” in Lightwake. "
            "You can change it in Settings → Notifications"
        ),
        "why_link": "Settings → Notifications",
        "someone": "Someone",
        "kinds": {
            "mention": "Mentions",
            "reply": "Replies",
            "approval_request": "Approval requests",
            "approval_result": "Approval outcome",
            "access_granted": "Project access",
            "proposal_accepted": "Accepted proposals",
        },
        "roles": {"editor": "editor", "viewer": "viewer", "client": "client", "owner": "owner"},
        "subject": {
            "mention": "{by} mentioned you in “{project}”",
            "reply": "{by} replied in “{project}”",
            "approval_request": "{by} asks you to approve a spend in “{project}”",
            "approval_result_approved": "Your spend was approved",
            "approval_result_rejected": "Your spend was rejected",
            "access_granted": "You now have access to “{project}”",
            "proposal_accepted": "{by} accepted your proposal in “{project}”",
        },
        "body": {
            "mention": "{by} mentioned you in a comment on “{project}” ({label}):",
            "reply": "{by} replied in a thread on “{project}” ({label}):",
            "approval_request": (
                "{by} asks you to approve a spend of {cost} {unit} in “{project}”: {what}. "
                "Nothing is spent until you approve it."
            ),
            "approval_result_approved": "The owner approved the spend “{what}”.",
            "approval_result_rejected": "The owner rejected the spend “{what}”.",
            "access_granted": "You now have access to “{project}” as {role}.",
            "proposal_accepted": "{by} accepted your proposal in “{project}” ({applied} changes): {summary}",
        },
        "invite_subject": "{inviter} invites you to {workspace} on Lightwake",
        "invite_body": "{inviter} invited you to {workspace} on Lightwake as {role}.",
        "invite_project": "You will have access to the project “{project}”.",
        "invite_cta": "Accept the invitation",
        "invite_expires": "The invitation expires on {date}.",
        "invite_why": (
            "You get this email because {inviter} entered your address to invite you. If you did "
            "not expect it, ignore it: nothing happens unless you open the link"
        ),
        "invite_link_label": "Invitation link:",
    },
}


def _wrap_html(lines: list[str], button: tuple[str, str] | None, footer_html: str) -> str:
    """Inline styles only, system fonts, no images."""
    paragraphs = "".join(
        f'<p style="margin:0 0 14px;line-height:1.5">{line}</p>' for line in lines if line
    )
    cta = ""
    if button:
        label, href = button
        cta = (
            f'<p style="margin:20px 0"><a href="{escape(href, quote=True)}" '
            'style="background:#1f2937;color:#ffffff;text-decoration:none;padding:10px 16px;'
            f'border-radius:6px;display:inline-block">{escape(label)}</a></p>'
        )
    return (
        '<!doctype html><html><body style="margin:0;padding:24px;background:#ffffff;color:#111827;'
        'font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;font-size:15px">'
        f'<div style="max-width:520px">{paragraphs}{cta}'
        '<hr style="border:0;border-top:1px solid #e5e7eb;margin:24px 0">'
        f'<p style="margin:0;color:#6b7280;font-size:12px;line-height:1.5">{footer_html}</p>'
        "</div></body></html>"
    )


def _settings_url(origin: str) -> str:
    return f"{origin}/ajustes/notificaciones" if origin else ""


def render_notification(
    kind: str,
    payload: dict[str, Any],
    *,
    lang: str,
    origin: str = "",
    by_name: str | None = None,
    project_title: str | None = None,
    project_slug: str | None = None,
    recipient_name: str | None = None,
) -> Rendered:
    c = COPY[pick_language(lang)]
    by = clean(by_name, 80) or c["someone"]
    project = clean(project_title or payload.get("project_title"), 120)
    values: dict[str, str] = {
        "by": by,
        "project": project,
        "label": clean(payload.get("label"), 60),
        "what": clean(payload.get("label"), 120),
        "cost": clean(payload.get("cost")),
        "unit": clean(payload.get("unit"), 20),
        "role": c["roles"].get(str(payload.get("role")), clean(payload.get("role"), 20)),
        "applied": clean(payload.get("applied") or 0, 6),
        "summary": clean(payload.get("summary"), EXCERPT_CHARS),
    }
    key = kind
    if kind == "approval_result":
        key = "approval_result_" + (
            "approved" if payload.get("status") == "approved" else "rejected"
        )
    if key not in c["subject"]:
        key = "access_granted"  # unknown kinds never reach here; keep the renderer total
    subject = c["subject"][key].format(**values)
    body = c["body"][key].format(**values)
    # a comment is quoted only as a short excerpt, never in full
    excerpt = clean(payload.get("excerpt"), EXCERPT_CHARS) if kind in ("mention", "reply") else ""
    link = f"{origin}/p/{quote(project_slug or '', safe='')}" if origin and project_slug else ""
    kind_name = c["kinds"].get(kind, kind)
    why = c["why"].format(kind=kind_name)
    settings_url = _settings_url(origin)
    hello = (
        c["hello"].format(name=clean(recipient_name, 80)) if recipient_name else c["hello_plain"]
    )

    text_lines = [hello, "", body]
    if excerpt:
        text_lines += ["", f"> {excerpt}"]
    if link:
        text_lines += ["", f"{c['open']}: {link}"]
    text_lines += ["", "--", why + (f": {settings_url}" if settings_url else ".")]
    html_lines = [escape(hello), escape(body)]
    if excerpt:
        html_lines.append(
            '<span style="display:block;border-left:3px solid #d1d5db;padding-left:10px;'
            f'color:#374151">{escape(excerpt)}</span>'
        )
    footer = escape(why)
    if settings_url:
        footer += f': <a href="{escape(settings_url, quote=True)}" style="color:#6b7280">{escape(c["why_link"])}</a>'
    else:
        footer += "."
    return Rendered(
        subject,
        "\n".join(text_lines) + "\n",
        _wrap_html(html_lines, (c["open"], link) if link else None, footer),
    )


def render_invitation(
    *,
    lang: str,
    link: str,
    inviter: str | None,
    workspace: str,
    role: str,
    project_title: str | None = None,
    expires: str | None = None,
) -> Rendered:
    c = COPY[pick_language(lang)]
    who = clean(inviter, 80) or c["someone"]
    ws = clean(workspace, 120) or "Lightwake"
    values = {
        "inviter": who,
        "workspace": ws,
        "role": c["roles"].get(role, clean(role, 20)),
    }
    subject = c["invite_subject"].format(**values)
    lines = [c["hello_plain"], c["invite_body"].format(**values)]
    if project_title:
        lines.append(c["invite_project"].format(project=clean(project_title, 120)))
    if expires:
        lines.append(c["invite_expires"].format(date=clean(expires, 20)))
    why = c["invite_why"].format(inviter=who)
    text = "\n\n".join(lines) + f"\n\n{c['invite_cta']}: {link}\n\n--\n{why}.\n"
    html = _wrap_html(
        [escape(line) for line in lines]
        + [
            f'<span style="color:#6b7280;font-size:13px">{escape(c["invite_link_label"])} '
            f'<a href="{escape(link, quote=True)}" style="color:#6b7280">{escape(link)}</a></span>'
        ],
        (c["invite_cta"], link),
        escape(why) + ".",
    )
    return Rendered(subject, text, html)
