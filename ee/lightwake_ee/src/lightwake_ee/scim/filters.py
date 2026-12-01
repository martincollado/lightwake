# SPDX-License-Identifier: LicenseRef-Lightwake-Commercial
"""The SCIM filter subset identity providers use to find a user: `<attribute> eq <value>`.

Okta and Entra ID look a person up by `userName eq "..."` (or `externalId eq`) before creating
them. Anything richer (`co`, `sw`, `and`, `or`, grouping) answers `invalidFilter`.
"""

from dataclasses import dataclass
import re

from lightwake_ee.scim.errors import ScimError

_FILTER = re.compile(
    r'^\s*(?P<attr>[A-Za-z][A-Za-z0-9_.:]*)\s+(?P<op>eq)\s+(?P<value>"(?:[^"\\]|\\.)*"|true|false)\s*$',
    re.IGNORECASE,
)
#: SCIM attribute names are case-insensitive; maps the spelling to the column we compare.
ATTRIBUTES = {
    "username": "user_name",
    "externalid": "external_id",
    "id": "id",
    "active": "active",
    "emails.value": "user_name",
}


@dataclass(frozen=True)
class Eq:
    column: str  # "user_name" | "external_id" | "id" | "active"
    value: str | bool


def parse_filter(expression: str) -> Eq:
    match = _FILTER.match(expression)
    if match is None:
        raise ScimError(
            400,
            'only filters of the form `userName eq "value"` are supported',
            "invalidFilter",
        )
    attr = ATTRIBUTES.get(match["attr"].lower())
    if attr is None:
        raise ScimError(400, f"cannot filter by {match['attr']}", "invalidFilter")
    raw = match["value"]
    if raw.lower() in ("true", "false"):
        if attr != "active":
            raise ScimError(400, "a boolean only compares with `active`", "invalidFilter")
        return Eq(attr, raw.lower() == "true")
    if attr == "active":
        raise ScimError(400, "`active` compares with true or false", "invalidFilter")
    text = re.sub(r"\\(.)", r"\1", raw[1:-1])
    return Eq(attr, text.strip().lower() if attr == "user_name" else text)
