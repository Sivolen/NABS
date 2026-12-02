"""Restore schema preparation must never silently accept an older table shape."""

import unittest
from types import SimpleNamespace

from sqlalchemy import Column, Integer, MetaData, Table, create_engine, inspect

import nabs_test_stubs

nabs_test_stubs.install_if_missing()

from scripts.prepare_restore_schema import prepare_restore_tables  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
