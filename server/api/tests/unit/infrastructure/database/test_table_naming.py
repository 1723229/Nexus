"""Every table is named by its domain, in the singular, and every identifier fits Postgres."""

import importlib.util
import re

from src.infrastructure.database.registry import import_models
from src.infrastructure.database.session import Base

DOMAINS = frozenset({"user", "project", "sandbox", "conversation", "schedule", "skill", "mcp", "model", "execution"})
"""The first segment of a table name."""

EXCEPTION_PREFIXES = ("crudauth_",)
"""Tables a library creates, whose names are constructor arguments of the library."""

POSTGRES_IDENTIFIER_LIMIT = 63
SNAKE_CASE = re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)*$")


def _tables() -> list[str]:
    import_models()

    return sorted(name for name in Base.metadata.tables if not name.startswith(EXCEPTION_PREFIXES))


def test_the_sweep_sees_the_tables_it_claims_to():
    """Where the user module is carried, its table is among the ones swept; a project without it has none to sweep."""
    names = _tables()

    if importlib.util.find_spec("src.modules.user") is not None:
        assert "user_account" in names
    else:
        assert names == []


def test_every_table_starts_with_a_domain():
    assert [name for name in _tables() if name.split("_")[0] not in DOMAINS] == []


def test_every_table_is_snake_case_and_singular():
    assert [name for name in _tables() if not SNAKE_CASE.match(name)] == []
    assert [name for name in _tables() if name.endswith("s")] == []


def test_every_identifier_fits_in_postgres():
    import_models()
    too_long: list[str] = []
    for table in Base.metadata.tables.values():
        names = [table.name, *(index.name for index in table.indexes), *(constraint.name for constraint in table.constraints)]
        too_long.extend(str(name) for name in names if name and len(str(name)) > POSTGRES_IDENTIFIER_LIMIT)

    assert too_long == []
