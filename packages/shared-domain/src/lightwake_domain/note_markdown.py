# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Markdown subset of a note's text (pure, no I/O).

A note's `text` is a small subset of Markdown: `#` titles, paragraphs, `- ` and `1. ` lists,
`- [ ]`/`- [x]` checkboxes, `> ` quotes, `**bold**`, `*italic*`, links
`[text](lw://shot|site|ref/<uuid>)` and images `![](lw://asset/<uuid>)`. The first line is still
the title. Nothing is migrated: plain text is already valid Markdown.

`strip_note_markdown` gives the text WITHOUT the marks, for what is not rendered as Markdown (the
`what` of a shot a note is promoted to)."""

import re

_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_BLOCK_PREFIX = re.compile(
    r"""^[ \t]*
        (?:>[ \t]?)*                          # quotes (possibly nested)
        (?:\#{1,6}[ \t]+                      # titles
          |[-*+][ \t]+\[[ xX]\][ \t]+         # checkboxes
          |[-*+][ \t]+                        # bullets
        )?""",
    re.VERBOSE,
)
_TRAILING_HASHES = re.compile(r"[ \t]+#+[ \t]*$")
_BOLD = re.compile(r"(\*\*|__)(?=\S)(.+?)(?<=\S)\1")
_ITALIC = re.compile(r"(?<![*\w])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?!\*)")
_BLANKS = re.compile(r"\n{3,}")


def strip_note_markdown(text: str) -> str:
    """`text` without Markdown marks: titles, quotes, bullets and checkboxes lose their prefix
    (numbered lists keep their «1.»), `**bold**` and `*italic*` lose their asterisks, a link keeps
    its text and an image goes away. Line structure is kept; blank runs collapse to one."""
    text = _IMAGE.sub("", text.replace("\r\n", "\n"))
    text = _LINK.sub(r"\1", text)
    lines = []
    for line in text.split("\n"):
        line = _BLOCK_PREFIX.sub("", line, count=1)
        line = _TRAILING_HASHES.sub("", line)
        line = _BOLD.sub(r"\2", line)
        line = _ITALIC.sub(r"\1", line)
        lines.append(line.rstrip())
    return _BLANKS.sub("\n\n", "\n".join(lines)).strip()
