"""Prepare restore tables, or upgrade all application tables with --all.

Run with the NABS virtualenv from the repository root before starting web/worker.
"""

import argparse
import os
import sys
from pathlib import Path

from sqlalchemy import String, Text, inspect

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


def prepare_tables(connection, tables):
    """Check existing columns before creating missing tables in dependency order."""
    inspector = inspect(connection)
    missing_tables = []
    for table in tables:
        if inspector.has_table(table.name):
            actual = {column["name"] for column in inspector.get_columns(table.name)}
            missing = {column.name for column in table.columns} - actual
            if missing:
                names = ", ".join(sorted(missing))
                raise RuntimeError(
                    f"Database table {table.name} lacks columns {names}; "
                    "apply a reviewed database migration before starting services"
                )
        else:
            missing_tables.append(table)
    for table in missing_tables:
        table.create(connection, checkfirst=True)


def prepare_restore_tables(connection, models):
    prepare_tables(connection, (model.__table__ for model in models))


def prepare_application_schema(connection, metadata):
    if connection.dialect.name == "postgresql":
        connection.exec_driver_sql("SET LOCAL lock_timeout = '10s'")
    prepare_tables(connection, metadata.sorted_tables)
    if connection.dialect.name != "postgresql":
        return
    inspector = inspect(connection)
    columns = inspector.get_columns("custom_drivers")
    column_type = next(c["type"] for c in columns if c["name"] == "drivers_commands")
    if isinstance(column_type, String) and not isinstance(column_type, Text):
        connection.exec_driver_sql(
            "ALTER TABLE custom_drivers ALTER COLUMN drivers_commands TYPE TEXT"
        )
    elif not isinstance(column_type, Text):
        raise RuntimeError("Unexpected column type for custom_drivers.drivers_commands")
    for index in inspector.get_indexes("custom_drivers"):
        if (
            index["name"] == "ix_custom_drivers_drivers_commands"
            and index["column_names"] == ["drivers_commands"]
            and not index["unique"]
        ):
            connection.exec_driver_sql("DROP INDEX ix_custom_drivers_drivers_commands")
            break


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--all", action="store_true", help="Prepare all NABS tables")
    args = parser.parse_args()
    with app.app_context(), db.engine.begin() as connection:
        if args.all:
            prepare_application_schema(connection, db.metadata)
            print("NABS tables ready; no device operations started.")
            return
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
