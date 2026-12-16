# Copyright 2026 360ERP (<https://www.360erp.com>)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).

from odoo.tests import tagged

from .common import TestStockValuationClosingCommon


@tagged("post_install", "-at_install")
class TestRevaluationRealTimeMove(TestStockValuationClosingCommon):
    """Adjust Valuation of real-time moves, whose journal entries Odoo corrects."""

    def _create_real_time_product(self, cost_method):
        category = self._create_category("Real Time", cost_method=cost_method)
        category.property_valuation = "real_time"
        self._set_revaluation_account(
            self.category_revaluation_account, category=category
        )
        return self._create_product("Real Time Move", 10.0, category=category)

    def _get_location_with_account(self, usage):
        location = self.env["stock.location"].search(
            [("usage", "=", usage), ("company_id", "=", self.company.id)], limit=1
        )
        location.valuation_account_id = self._create_account(
            "Location Valuation", "XLOC001"
        )
        return location

    def _check_correction(self, cost_method, usage):
        """10 received at 10 from a location with a valuation account, corrected
        to 120: Odoo brings the entry of the move to 120 itself, so the ledger
        should follow the inventory value, not exceed it."""
        location = self._get_location_with_account(usage)
        product = self._create_real_time_product(cost_method)
        move = self._make_in_move(
            product, 10.0, unit_cost=10.0, location_id=location.id
        )
        self.assertTrue(move.account_move_id, "The move should have its own entry.")
        self.assertEqual(self._ledger_balance(product), 100.0)

        product_value = self.ProductValue.create({"move_id": move.id, "value": 120.0})

        self.assertEqual(product.total_value, 120.0)
        self.assertEqual(
            self._ledger_balance(product),
            120.0,
            "The correction should reach stock valuation once.",
        )
        self.assertFalse(product_value.account_move_id)

    def _check_correction_partly_written_off(self, cost_method):
        """10 received from a vendor at 10, 4 written off, receipt corrected to
        120: Odoo raises the write-off from 40 to 48, the 6 left go from 60 to
        72, so the revaluation is 20."""
        location = self._get_location_with_account("inventory")
        product = self._create_real_time_product(cost_method)
        move = self._receive(product, 10.0, self.CLOSING_DATE, unit_cost=10.0)
        # The vendor bill
        self._post_entry([(self.stock_valuation_account, 100.0, product)])
        self._make_out_move(product, 4.0, location_dest_id=location.id)
        self.assertEqual(self._ledger_balance(product), 60.0)

        product_value = self.ProductValue.create({"move_id": move.id, "value": 120.0})

        self.assertEqual(product.total_value, 72.0)
        self.assertEqual(self._ledger_balance(product), 72.0)
        self._assert_revaluation_move(
            product_value, 20.0, self.category_revaluation_account
        )

    def _ledger_balance(self, product):
        lines = self.env["account.move.line"].search(
            [
                ("account_id", "=", self.stock_valuation_account.id),
                ("product_id", "=", product.id),
                ("parent_state", "=", "posted"),
            ]
        )
        return sum(lines.mapped("balance"))

    def test_fifo_inventory_gain(self):
        self._check_correction("fifo", "inventory")

    def test_avco_inventory_gain(self):
        self._check_correction("average", "inventory")

    def test_fifo_production(self):
        self._check_correction("fifo", "production")

    def test_avco_production(self):
        self._check_correction("average", "production")

    def test_fifo_partly_written_off(self):
        self._check_correction_partly_written_off("fifo")

    def test_avco_partly_written_off(self):
        self._check_correction_partly_written_off("average")
