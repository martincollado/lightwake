# SPDX-License-Identifier: AGPL-3.0-or-later
"""Writes every email Lightwake's base sends, in both languages, to `.mail-preview/` (HTML and
plain text), with invented data, so a change to the templates can be looked at in a browser
before it reaches anyone. `--send ADDRESS` mails them instead, through `SMTP_URL`/`SMTP_FROM`
(run it where those are set; nothing else is touched: no database, no job).

    uv run python scripts/mail_preview.py [--origin https://studio.example] [--send me@example.com]
"""

import argparse
from datetime import date
from pathlib import Path

from lightwake_domain import mail
from lightwake_domain import mail_templates as m

ORIGIN = "https://studio.lightwake.app"
TODAY = date(2026, 12, 6)


def cases(origin: str) -> dict[str, m.Rendered]:
    out: dict[str, m.Rendered] = {}
    common = dict(
        origin=origin,
        by_name="Lucía Gómez",
        project_title="Esta amada casa mía",
        project_slug="esta-amada-casa-mia",
        recipient_name="Martin",
    )
    for lang in m.LANGUAGES:
        out[f"{lang}-01-login"] = m.render_magic_link(
            lang=lang,
            url=f"{origin}/api/auth/magic-link/verify?token=EXAMPLE",
            minutes=5,
            origin=origin,
            email="lucia@productoranorte.es",
            today=TODAY,
        )
        out[f"{lang}-02-invitation"] = m.render_invitation(
            lang=lang,
            link=f"{origin}/invitacion/EXAMPLE",
            inviter="Lucía Gómez",
            workspace="Productora Norte",
            role="editor",
            project_title="Esta amada casa mía",
            expires=date(2026, 12, 13),
            origin=origin,
            today=TODAY,
        )
        excerpt = "@martin ¿podemos mover la toma al amanecer? La marea baja a las 7:40 y la luz entra rasante por el puerto."
        out[f"{lang}-03-mention"] = m.render_notification(
            "mention", {"label": "4.2", "excerpt": excerpt}, lang=lang, **common
        )
        out[f"{lang}-04-reply"] = m.render_notification(
            "reply",
            {
                "label": "4.2",
                "excerpt": "Perfecto, lo dejo a las 7:30. Llevo el filtro ND y el trípode bajo.",
            },
            lang=lang,
            **common,
        )
        out[f"{lang}-05-approval-request"] = m.render_notification(
            "approval_request",
            {"label": "Fotograma del plano 4.2 · 4 variantes", "cost": "0.36", "unit": "USD"},
            lang=lang,
            **common,
        )
        out[f"{lang}-06-approval-result"] = m.render_notification(
            "approval_result",
            {"label": "Fotograma del plano 4.2 · 4 variantes", "status": "approved"},
            lang=lang,
            **common,
        )
        out[f"{lang}-07-access"] = m.render_notification(
            "access_granted", {"role": "viewer"}, lang=lang, **common
        )
        out[f"{lang}-08-proposal"] = m.render_notification(
            "proposal_accepted",
            {
                "applied": 6,
                "summary": (
                    "Reordena la escena 4 para rodar con la marea baja y añade dos planos de "
                    "recurso del puerto."
                ),
            },
            lang=lang,
            **common,
        )
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--origin", default=ORIGIN)
    ap.add_argument("--out", default=".mail-preview")
    ap.add_argument("--send", metavar="ADDRESS")
    ap.add_argument("--only", default="", help="substring of the case names to keep")
    args = ap.parse_args()
    rendered = {k: v for k, v in cases(args.origin).items() if args.only in k}
    if args.send:
        cfg = mail.config()
        if cfg is None:
            raise SystemExit("SMTP_URL is not set")
        for name, r in rendered.items():
            mail.send(cfg, mail.build_message(cfg, args.send, r.subject, r.text, r.html))
            print("sent", name)
        return
    out = Path(args.out)
    out.mkdir(exist_ok=True)
    for name, r in rendered.items():
        (out / f"{name}.html").write_text(r.html)
        (out / f"{name}.txt").write_text(f"Subject: {r.subject}\n\n{r.text}")
    print(f"{len(rendered)} mails in {out}/")


if __name__ == "__main__":
    main()
