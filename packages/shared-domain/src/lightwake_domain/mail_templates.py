# SPDX-License-Identifier: AGPL-3.0-or-later
"""The emails Lightwake sends (collaboration, ADR-038; the sign-in link), in the recipient's
language (Spanish or English): a plain-text body and its HTML twin, built from the shell and
blocks of `mail_template` (design/lightwake.pen, «Sección · Correos»).

Rules, on purpose: no tracking pixel, no script, inline styles only, and no image but the static
header shot of the "door" mails (sign-in, invitation); every interpolated value is escaped for
HTML and stripped of control characters; a comment is quoted only as a short excerpt
(`EXCERPT_CHARS`), whatever the project's privacy; a cost appears only in an approval request
(which only owners receive). The footer says why the mail arrived and where to change it
(Cuenta → Notificaciones); an invitation says who invited and that it can be ignored.
"""

from dataclasses import dataclass
from datetime import date
import re
from typing import Any
from urllib.parse import quote, urlsplit

from lightwake_domain import mail_template as t

EXCERPT_CHARS = 140
LANGUAGES = ("es", "en")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_SPACE = re.compile(r"\s+")
_SHOT_CODE = re.compile(r"^\d+\.\d+$")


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
        "tagline": "Planificación de rodajes",
        "hero_caption": "1.1 · Marea baja · Viñeta",
        "hero_alt": "Plano aéreo de un pueblo de costa al atardecer",
        "fallback": "Si el botón no funciona, copia este enlace en el navegador:",
        "months": [
            "ene",
            "feb",
            "mar",
            "abr",
            "may",
            "jun",
            "jul",
            "ago",
            "sep",
            "oct",
            "nov",
            "dic",
        ],
        "why": (
            "Recibes este correo porque activaste el aviso por correo de «{kind}» en "
            "Lightwake. Puedes cambiarlo en"
        ),
        "why_link": "Cuenta → Notificaciones",
        "someone": "Alguien",
        "canvas": "del lienzo",
        "shot": "del plano {code}",
        "named": "sobre «{label}»",
        "slate_shot": "plano {code}",
        "kinds": {
            "mention": "Menciones",
            "reply": "Respuestas",
            "approval_request": "Peticiones de aprobación",
            "approval_result": "Resultado de una aprobación",
            "access_granted": "Acceso a un proyecto",
            "proposal_accepted": "Propuestas aceptadas",
        },
        "slate": {
            "mention": "Mención",
            "reply": "Respuesta",
            "approval_request": "Aprobación",
            "approval_result": "Aprobación",
            "access_granted": "Acceso",
            "proposal_accepted": "Propuesta",
        },
        "roles": {
            "editor": "editor",
            "viewer": "lector",
            "client": "cliente",
            "owner": "propietario",
        },
        "keys": {
            "workspace": "Espacio",
            "project": "Proyecto",
            "role": "Papel",
            "expires": "Caduca",
            "what": "Qué",
            "cost": "Coste",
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
        "kicker": {
            "mention": "Mención · {project}",
            "reply": "Respuesta · {project}",
            "approval_request": "Aprobación · Pendiente",
            "approval_result_approved": "Aprobación · Aprobada",
            "approval_result_rejected": "Aprobación · Rechazada",
            "access_granted": "Acceso · {project}",
            "proposal_accepted": "Propuesta · Aceptada",
        },
        "title": {
            "mention": "{first} te ha mencionado",
            "reply": "{first} ha contestado",
            "approval_request": "{first} pide aprobar un gasto",
            "approval_result_approved": "Tu gasto ha sido aprobado",
            "approval_result_rejected": "Tu gasto ha sido rechazado",
            "access_granted": "Ya tienes acceso a «{project}»",
            "proposal_accepted": "{first} ha aceptado tu propuesta",
        },
        "body": {
            "mention": "{by} te ha mencionado en un comentario {where} en «{project}»:",
            "reply": "{by} ha contestado en un hilo {where} en «{project}»:",
            "approval_request": (
                "{by} pide que apruebes un gasto de {cost} {unit} en «{project}»: {what}. "
                "No se gasta nada hasta que lo apruebes."
            ),
            "approval_result_approved": "El propietario ha aprobado el gasto «{what}».",
            "approval_result_rejected": "El propietario ha rechazado el gasto «{what}».",
            "access_granted": "Tienes acceso a «{project}» como {role}.",
            "proposal_accepted": "{by} ha aceptado tu propuesta en «{project}» ({applied} cambios):",
        },
        "approval_lead": "En «{project}». No se gasta nada hasta que lo apruebes.",
        "cta": {
            "mention": "Abrir el comentario",
            "reply": "Abrir el hilo",
            "approval_request": "Revisar la petición",
            "approval_result_approved": "Abrir en Lightwake",
            "approval_result_rejected": "Abrir en Lightwake",
            "access_granted": "Abrir el proyecto",
            "proposal_accepted": "Ver los cambios",
        },
        "invite_slate": "Invitación · {date}",
        "invite_kicker": "Invitación · {role}",
        "invite_title": "{first} te invita a {workspace}",
        "invite_preheader": "Entrarás como {role}. La invitación caduca el {date}.",
        "invite_preheader_plain": "Entrarás como {role}.",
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
        "login_subject": "Tu enlace para entrar en Lightwake",
        "login_preheader": "Caduca en {minutes} minutos y solo sirve una vez.",
        "login_slate": "Acceso · {date}",
        "login_kicker": "Acceso · Enlace de entrada",
        "login_title": "Entra en Lightwake",
        "login_body": (
            "Has pedido entrar en Lightwake con esta dirección. Pulsa el botón y entrarás sin "
            "contraseña."
        ),
        "login_cta": "Entrar en Lightwake",
        "login_note": "Caduca en {minutes} minutos · Un solo uso",
        "login_why": (
            "Recibes este correo porque alguien pidió entrar en Lightwake con esta dirección. Si no "
            "has sido tú, ignóralo: sin abrir el enlace no pasa nada."
        ),
        "login_link_label": "Enlace para entrar:",
    },
    "en": {
        "hello": "Hi {name},",
        "hello_plain": "Hi,",
        "open": "Open in Lightwake",
        "tagline": "Shoot planning",
        "hero_caption": "1.1 · Low tide · Frame",
        "hero_alt": "Aerial shot of a seaside town at dusk",
        "fallback": "If the button does not work, copy this link into your browser:",
        "months": [
            "Jan",
            "Feb",
            "Mar",
            "Apr",
            "May",
            "Jun",
            "Jul",
            "Aug",
            "Sep",
            "Oct",
            "Nov",
            "Dec",
        ],
        "why": (
            "You get this email because you turned on email alerts for “{kind}” in Lightwake. "
            "You can change it in"
        ),
        "why_link": "Account → Notifications",
        "someone": "Someone",
        "canvas": "on the canvas",
        "shot": "on shot {code}",
        "named": "on “{label}”",
        "slate_shot": "shot {code}",
        "kinds": {
            "mention": "Mentions",
            "reply": "Replies",
            "approval_request": "Approval requests",
            "approval_result": "Approval outcome",
            "access_granted": "Project access",
            "proposal_accepted": "Accepted proposals",
        },
        "slate": {
            "mention": "Mention",
            "reply": "Reply",
            "approval_request": "Approval",
            "approval_result": "Approval",
            "access_granted": "Access",
            "proposal_accepted": "Proposal",
        },
        "roles": {"editor": "editor", "viewer": "viewer", "client": "client", "owner": "owner"},
        "keys": {
            "workspace": "Workspace",
            "project": "Project",
            "role": "Role",
            "expires": "Expires",
            "what": "What",
            "cost": "Cost",
        },
        "subject": {
            "mention": "{by} mentioned you in “{project}”",
            "reply": "{by} replied in “{project}”",
            "approval_request": "{by} asks you to approve a spend in “{project}”",
            "approval_result_approved": "Your spend was approved",
            "approval_result_rejected": "Your spend was rejected",
            "access_granted": "You now have access to “{project}”",
            "proposal_accepted": "{by} accepted your proposal in “{project}”",
        },
        "kicker": {
            "mention": "Mention · {project}",
            "reply": "Reply · {project}",
            "approval_request": "Approval · Pending",
            "approval_result_approved": "Approval · Approved",
            "approval_result_rejected": "Approval · Rejected",
            "access_granted": "Access · {project}",
            "proposal_accepted": "Proposal · Accepted",
        },
        "title": {
            "mention": "{first} mentioned you",
            "reply": "{first} replied",
            "approval_request": "{first} asks you to approve a spend",
            "approval_result_approved": "Your spend was approved",
            "approval_result_rejected": "Your spend was rejected",
            "access_granted": "You now have access to “{project}”",
            "proposal_accepted": "{first} accepted your proposal",
        },
        "body": {
            "mention": "{by} mentioned you in a comment {where} in “{project}”:",
            "reply": "{by} replied in a thread {where} in “{project}”:",
            "approval_request": (
                "{by} asks you to approve a spend of {cost} {unit} in “{project}”: {what}. "
                "Nothing is spent until you approve it."
            ),
            "approval_result_approved": "The owner approved the spend “{what}”.",
            "approval_result_rejected": "The owner rejected the spend “{what}”.",
            "access_granted": "You now have access to “{project}” as {role}.",
            "proposal_accepted": "{by} accepted your proposal in “{project}” ({applied} changes):",
        },
        "approval_lead": "In “{project}”. Nothing is spent until you approve it.",
        "cta": {
            "mention": "Open the comment",
            "reply": "Open the thread",
            "approval_request": "Review the request",
            "approval_result_approved": "Open in Lightwake",
            "approval_result_rejected": "Open in Lightwake",
            "access_granted": "Open the project",
            "proposal_accepted": "See the changes",
        },
        "invite_slate": "Invitation · {date}",
        "invite_kicker": "Invitation · {role}",
        "invite_title": "{first} invites you to {workspace}",
        "invite_preheader": "You will join as {role}. The invitation expires on {date}.",
        "invite_preheader_plain": "You will join as {role}.",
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
        "login_subject": "Your link to sign in to Lightwake",
        "login_preheader": "It expires in {minutes} minutes and works only once.",
        "login_slate": "Sign-in · {date}",
        "login_kicker": "Sign-in · Login link",
        "login_title": "Sign in to Lightwake",
        "login_body": (
            "You asked to sign in to Lightwake with this address. Press the button and you are in, "
            "no password needed."
        ),
        "login_cta": "Sign in to Lightwake",
        "login_note": "Expires in {minutes} minutes · Single use",
        "login_why": (
            "You get this email because someone asked to sign in to Lightwake with this address. "
            "If it was not you, ignore it: nothing happens unless you open the link."
        ),
        "login_link_label": "Sign-in link:",
    },
}


# ── shared pieces (also used by extensions) ──────────────────────────────────


def signature(lang: str, origin: str = "") -> str:
    """The mono line at the bottom: «Lightwake · Planificación de rodajes · studio.lightwake.app»."""
    c = COPY[pick_language(lang)]
    host = urlsplit(origin).hostname or "" if origin else ""
    return " · ".join(p for p in ("Lightwake", c["tagline"], host) if p)


def door_hero(lang: str, origin: str) -> t.Hero | None:
    """The header shot of the mails that open a door (sign-in, invitation, waitlist)."""
    src = t.hero_src(origin)
    if not src:
        return None
    c = COPY[pick_language(lang)]
    return t.Hero(src=src, caption=c["hero_caption"], alt=c["hero_alt"])


def short_date(value: date, lang: str) -> str:
    """«13 dic 2026» / «13 Dec 2026»."""
    c = COPY[pick_language(lang)]
    return f"{value.day} {c['months'][value.month - 1]} {value.year}"


def slate_date(value: date, lang: str = "es") -> str:
    """The day the mail goes, in the slate: «06.12» in Spanish, «6 Dec» in English (where 06.12
    reads as June)."""
    if pick_language(lang) == "en":
        return f"{value.day} {COPY['en']['months'][value.month - 1]}"
    return f"{value.day:02d}.{value.month:02d}"


def first_name(name: str) -> str:
    return name.split(" ", 1)[0] if name else name


def _where(c: dict[str, Any], label: str) -> str:
    if not label or label == "canvas":
        return c["canvas"]
    if _SHOT_CODE.match(label):
        return c["shot"].format(code=label)
    return c["named"].format(label=label)


def _slate_target(c: dict[str, Any], label: str) -> str:
    if _SHOT_CODE.match(label or ""):
        return c["slate_shot"].format(code=label)
    return ""


def _settings_url(origin: str) -> str:
    return f"{origin}/cuenta/notificaciones" if origin else ""


# ── renderers ────────────────────────────────────────────────────────────────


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
    language = pick_language(lang)
    c = COPY[language]
    by = clean(by_name, 80) or c["someone"]
    project = clean(project_title or payload.get("project_title") or payload.get("title"), 120)
    label = clean(payload.get("label"), 60)
    values: dict[str, str] = {
        "by": by,
        "first": first_name(by),
        "project": project,
        "label": label,
        "where": _where(c, label),
        "what": clean(payload.get("label"), 120),
        "cost": clean(payload.get("cost")),
        "unit": clean(payload.get("unit"), 20),
        "role": c["roles"].get(str(payload.get("role")), clean(payload.get("role"), 20)),
        "applied": clean(payload.get("applied") or 0, 6),
    }
    key = kind
    if kind == "approval_result":
        key = "approval_result_" + (
            "approved" if payload.get("status") == "approved" else "rejected"
        )
    if key not in c["subject"]:
        key = "access_granted"  # unknown kinds never reach here; keep the renderer total
        kind = "access_granted"
    subject = c["subject"][key].format(**values)
    body = c["body"][key].format(**values)
    # a comment is quoted only as a short excerpt, never in full; a proposal by its summary
    excerpt = ""
    if kind in ("mention", "reply"):
        excerpt = clean(payload.get("excerpt"), EXCERPT_CHARS)
    elif kind == "proposal_accepted":
        excerpt = clean(payload.get("summary"), EXCERPT_CHARS)
    link = f"{origin}/p/{quote(project_slug or '', safe='')}" if origin and project_slug else ""
    why = c["why"].format(kind=c["kinds"].get(kind, kind))
    settings_url = _settings_url(origin)
    hello = (
        c["hello"].format(name=clean(recipient_name, 80)) if recipient_name else c["hello_plain"]
    )

    text_lines = [hello, "", body]
    if excerpt:
        text_lines += ["", f"> {excerpt}"]
    if link:
        text_lines += ["", f"{c['open']}: {link}"]
    text_lines += [
        "",
        "--",
        f"{why} {c['why_link']}" + (f": {settings_url}" if settings_url else "."),
    ]

    lead = c["approval_lead"].format(**values) if kind == "approval_request" else body
    blocks = [t.paragraph(lead)]
    if excerpt:
        blocks.append(t.quote(excerpt))
    if kind == "approval_request":
        k = c["keys"]
        blocks.append(
            t.rows(
                [
                    (k["project"], project),
                    (k["what"], values["what"]),
                    (k["cost"], f"{values['cost']} {values['unit']}".strip()),
                ]
            )
        )
    elif kind == "access_granted":
        k = c["keys"]
        blocks.append(t.rows([(k["project"], project), (k["role"], values["role"])]))
    if link:
        blocks.append(t.button(c["cta"][key], link))
    slate = " · ".join(p for p in (c["slate"].get(kind, ""), _slate_target(c, label)) if p)
    html = t.page(
        lang=language,
        preheader=excerpt or body,
        slate=slate,
        kicker=c["kicker"][key].format(**values),
        title=c["title"][key].format(**values),
        blocks=blocks,
        reason=why if settings_url else f"{why} {c['why_link']}.",
        reason_link=(c["why_link"] + ".", settings_url) if settings_url else None,
        signature=signature(language, origin),
        tone="warn" if kind == "approval_request" else "accent",
    )
    return Rendered(subject, "\n".join(text_lines) + "\n", html)


def render_invitation(
    *,
    lang: str,
    link: str,
    inviter: str | None,
    workspace: str,
    role: str,
    project_title: str | None = None,
    expires: date | str | None = None,
    origin: str = "",
    today: date | None = None,
) -> Rendered:
    language = pick_language(lang)
    c = COPY[language]
    who = clean(inviter, 80) or c["someone"]
    ws = clean(workspace, 120) or "Lightwake"
    role_name = c["roles"].get(role, clean(role, 20))
    values = {"inviter": who, "first": first_name(who), "workspace": ws, "role": role_name}
    if isinstance(expires, str):
        try:
            expires = date.fromisoformat(expires[:10])
        except ValueError:
            expires = None
    expires_text = short_date(expires, language) if expires else ""
    subject = c["invite_subject"].format(**values)
    lines = [c["hello_plain"], c["invite_body"].format(**values)]
    project = clean(project_title, 120) if project_title else ""
    if project:
        lines.append(c["invite_project"].format(project=project))
    if expires_text:
        lines.append(c["invite_expires"].format(date=expires_text))
    why = c["invite_why"].format(inviter=who) + "."
    text = "\n\n".join(lines) + f"\n\n{c['invite_cta']}: {link}\n\n--\n{why}\n"
    k = c["keys"]
    html = t.page(
        lang=language,
        preheader=(
            c["invite_preheader"].format(role=role_name, date=expires_text)
            if expires_text
            else c["invite_preheader_plain"].format(role=role_name)
        ),
        slate=c["invite_slate"].format(date=slate_date(today or date.today(), language)),
        kicker=c["invite_kicker"].format(role=role_name),
        title=c["invite_title"].format(**values),
        hero=door_hero(language, origin),
        blocks=[
            t.paragraph(c["invite_body"].format(**values)),
            t.rows(
                [
                    (k["workspace"], ws),
                    (k["project"], project),
                    (k["role"], role_name.capitalize()),
                    (k["expires"], expires_text),
                ]
            ),
            t.button(c["invite_cta"], link),
            t.fallback_link(c["fallback"], link),
        ],
        reason=why,
        signature=signature(language, origin),
    )
    return Rendered(subject, text, html)


def render_magic_link(
    *, lang: str, url: str, minutes: int, origin: str = "", today: date | None = None
) -> Rendered:
    """The sign-in link (Better Auth's magic link): the web app sends it, the API renders it."""
    language = pick_language(lang)
    c = COPY[language]
    note = c["login_note"].format(minutes=minutes)
    why = c["login_why"]
    text = (
        f"{c['login_title']}\n\n{c['login_body']}\n\n{c['login_cta']}: {url}\n\n"
        f"{note}\n\n--\n{why}\n"
    )
    html = t.page(
        lang=language,
        preheader=c["login_preheader"].format(minutes=minutes),
        slate=c["login_slate"].format(date=slate_date(today or date.today(), language)),
        kicker=c["login_kicker"],
        title=c["login_title"],
        hero=door_hero(language, origin),
        blocks=[
            t.paragraph(c["login_body"]),
            t.button(c["login_cta"], url),
            t.note(note),
            t.fallback_link(c["fallback"], url),
        ],
        reason=why,
        signature=signature(language, origin),
    )
    return Rendered(c["login_subject"], text, html)
