import os
import unittest
from unittest.mock import patch, MagicMock
from nornir.core.inventory import Defaults, Inventory
from app.modules.helpers import Helpers

os.environ["FLASK_ENV"] = "testing"


class TestHelpers(unittest.TestCase):
    @patch("app.modules.helpers.InitNornir")
    def test_nornir_driver_sql(self, mock_init_nornir):
        mock_nr = MagicMock()
        mock_init_nornir.return_value = mock_nr
        helpers = Helpers(conn_timeout=30)
        nr = helpers.nornir_driver_sql()
        self.assertEqual(nr, mock_nr)
        # Проверяем, что в inventory передан SQLInventoryCrypto
        call_args = mock_init_nornir.call_args[1]
        self.assertEqual(call_args["inventory"]["plugin"], "SQLInventoryCrypto")

    @patch("nornir.init_nornir.load_inventory")
    @patch("logging.handlers.RotatingFileHandler", side_effect=PermissionError)
    def test_sql_inventory_starts_without_a_writable_nornir_log(
        self, file_handler, load_inventory
    ):
        load_inventory.return_value = Inventory(
            hosts={}, groups={}, defaults=Defaults()
        )
        for ipaddress in (None, "192.0.2.10"):
            with self.subTest(ipaddress=ipaddress):
                with Helpers(ipaddress=ipaddress).nornir_driver_sql() as inventory:
                    self.assertFalse(inventory.config.logging.enabled)
        file_handler.assert_not_called()
        self.assertEqual(load_inventory.call_count, 2)
