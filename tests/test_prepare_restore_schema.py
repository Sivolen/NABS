"""Restore schema preparation must never silently accept an older table shape."""

import unittest
from types import SimpleNamespace

from sqlalchemy import Column, Integer, MetaData, Table, create_engine, inspect

import nabs_test_stubs

nabs_test_stubs.install_if_missing()

from scripts.prepare_restore_schema import (  # noqa: E402
    prepare_application_schema,
    prepare_restore_tables,
)


class PrepareRestoreSchemaTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite:///:memory:")
        self.addCleanup(self.engine.dispose)
        metadata = MetaData()
        self.table = Table(
            "restore_example",
            metadata,
            Column("id", Integer, primary_key=True),
            Column("expected", Integer),
        )
        self.models = (SimpleNamespace(__table__=self.table),)

    def test_creates_missing_table_and_can_run_again(self):
        with self.engine.begin() as connection:
            prepare_restore_tables(connection, self.models)
            prepare_restore_tables(connection, self.models)
            self.assertTrue(inspect(connection).has_table(self.table.name))

    def test_rejects_existing_table_missing_column(self):
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE restore_example (id INTEGER PRIMARY KEY)"
            )
            with self.assertRaisesRegex(RuntimeError, "lacks columns expected"):
                prepare_restore_tables(connection, self.models)
            self.assertEqual(
                {
                    column["name"]
                    for column in inspect(connection).get_columns(self.table.name)
                },
                {"id"},
            )

    def test_upgrade_creates_new_tables_and_preserves_existing_rows(self):
        from app import db
        from app.models import DeviceBackupJob, Devices

        with self.engine.begin() as connection:
            Devices.__table__.create(connection)
            connection.execute(Devices.__table__.insert().values(id=1))
            prepare_application_schema(connection, db.metadata)
            prepare_application_schema(connection, db.metadata)
            self.assertTrue(
                inspect(connection).has_table(DeviceBackupJob.__tablename__)
            )
            self.assertEqual(connection.scalar(Devices.__table__.select()), 1)

    def test_upgrade_rejects_missing_core_columns_before_creating_tables(self):
        from app import db
        from app.models import DeviceBackupJob, Devices

        with self.engine.begin() as connection:
            connection.exec_driver_sql("CREATE TABLE devices (id INTEGER PRIMARY KEY)")
            with self.assertRaisesRegex(
                RuntimeError, r"Database table devices lacks columns"
            ):
                prepare_application_schema(connection, db.metadata)
            self.assertFalse(
                inspect(connection).has_table(DeviceBackupJob.__tablename__)
            )


if __name__ == "__main__":
    unittest.main()
