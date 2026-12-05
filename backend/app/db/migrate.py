"""Run Alembic migrations from code (tests, start-up checks) on an existing engine or connection.

Command line equivalent: `alembic -c backend/alembic.ini upgrade head`.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional, Union

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.engine import Connection, Engine

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"


def alembic_config(connection: Optional[Connection] = None) -> Config:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(ALEMBIC_INI.parent / "migrations"))
    if connection is not None:
        cfg.attributes["connection"] = connection
    return cfg


def _run(bind: Union[Engine, Connection], fn, revision: str) -> None:
    if isinstance(bind, Engine):
        with bind.begin() as conn:
            fn(alembic_config(conn), revision)
    else:
        fn(alembic_config(bind), revision)


def upgrade(bind: Union[Engine, Connection], revision: str = "head") -> None:
    _run(bind, command.upgrade, revision)


def downgrade(bind: Union[Engine, Connection], revision: str) -> None:
    _run(bind, command.downgrade, revision)


def head_revision() -> Optional[str]:
    return ScriptDirectory.from_config(alembic_config()).get_current_head()


def current_revision(bind: Union[Engine, Connection]) -> Optional[str]:
    if isinstance(bind, Engine):
        with bind.connect() as conn:
            return MigrationContext.configure(conn).get_current_revision()
    return MigrationContext.configure(bind).get_current_revision()
