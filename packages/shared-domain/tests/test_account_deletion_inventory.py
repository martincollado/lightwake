# SPDX-License-Identifier: AGPL-3.0-or-later
"""Every column that says who a person is must be in `accounts.USER_COLUMNS`, so that a table added
later cannot quietly survive an account deletion. The columns are read from the ORM metadata."""

import re

from lightwake_domain.persistence import models  # noqa: F401  (registers the tables)
from lightwake_domain.persistence.base import Base
from lightwake_domain.services import accounts

#: names that usually mean "a person"
PERSON = re.compile(
    r"(^|_)(user|userId|email|actor|member|recipient|author|mentions)(_id)?$|_by$"
    r"|(author|_by)_name$"  # a person's name kept as text
    r"|(^|_)(user|display|given|family)_name$"  # the identity provider's copy (scim_users)
)
#: columns the pattern finds that are not about a person with an account
NOT_AN_ACCOUNT = {
    "cine_sources.author",  # the author of a public book or page
    "voice_blocks.author",  # free text of the script
    "snapshots.created_by",  # the connection (`web`, `mcp`), not who
    "notification_prefs.email",  # a switch: whether to send mail
    "assistant_messages.mentions",  # the `@` chips of a question: rows of the project
}


def _person_columns() -> set[str]:
    found = set()
    for table in Base.metadata.sorted_tables:
        for column in table.columns:
            targets = {fk.column.table.name for fk in column.foreign_keys}
            if targets & {"user", "members"} or PERSON.search(column.name):
                found.add(f"{table.name}.{column.name}")
    return found - NOT_AN_ACCOUNT


def test_every_column_about_a_person_says_what_deleting_the_account_does_with_it():
    found = _person_columns()
    assert found - set(accounts.USER_COLUMNS) == set(), (
        "new columns about a person: decide in services/accounts.py what deleting an account does"
    )
    assert set(accounts.USER_COLUMNS) - found == set(), "USER_COLUMNS names columns that are gone"
    assert set(accounts.USER_COLUMNS.values()) <= {
        "cascade",
        "set_null",
        "delete",
        "scrub",
        "keep",
    }


def test_what_a_foreign_key_does_is_what_the_list_says():
    does = {"cascade": "CASCADE", "set_null": "SET NULL"}
    for key, how in accounts.USER_COLUMNS.items():
        table, name = key.split(".")
        keys = list(Base.metadata.tables[table].columns[name].foreign_keys)
        if how == "set_null":
            assert keys, key  # without a foreign key nothing would empty it
        if how in does and keys:
            assert keys[0].ondelete == does[how], key
