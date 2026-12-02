"""Create missing restore tables only; never alter or delete existing data.

Run with the NABS virtualenv from the repository root before starting web/worker.
"""

import os
import sys
from pathlib import Path

from sqlalchemy import inspect

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("FLASK_ENV", "testing")

from app import app, db
from app.models import (
    RestoreProfile,
    DeviceRestoreProfile,
    RestoreJob,
    RestoreJobEvent,
    RestoreInspection,
)


def prepare_restore_tables(connection, models):
    """Create absent tables and fail if an existing restore table has drifted."""
    for model in models:
        table = model.__table__
        inspector = inspect(connection)
        if inspector.has_table(table.name):
            actual = {column["name"] for column in inspector.get_columns(table.name)}
            missing = {column.name for column in table.columns} - actual
            if missing:
                names = ", ".join(sorted(missing))
                raise RuntimeError(
                    f"Restore table {table.name} lacks columns {names}; "
                    "apply a reviewed database migration before starting services"
                )
        else:
            table.create(connection, checkfirst=True)


def main():
    with app.app_context(), db.engine.begin() as connection:
        prepare_restore_tables(
            connection,
            (
                RestoreProfile,
                DeviceRestoreProfile,
                RestoreJob,
                RestoreJobEvent,
                RestoreInspection,
            ),
        )
    print("Restore tables ready; no device operations started.")


if __name__ == "__main__":
    main()
