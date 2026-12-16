# Copyright 2026 360ERP (<https://www.360erp.com>)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).

from datetime import date
from unittest import skipUnless
from unittest.mock import patch

from odoo import fields
from odoo.tests import tagged

from odoo.addons.stock_account.models.product_value import (
    ProductValue as StandardProductValue,
)

from .common import TestStockValuationClosingCommon

# odoo/odoo#284174: Odoo posts the entries of product values and replays the
# valuation when one is edited.
ODOO_POSTS_PRODUCT_VALUES = hasattr(StandardProductValue, "_prepare_am_vals")


@tagged("post_install", "-at_install")
class TestRevaluationEdit(TestStockValuationClosingCommon):
    """A product value edited later (new date, new cost) updates its entry."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.fifo_category = cls._create_category("FIFO Category", cost_method="fifo")
        (cls.category | cls.fifo_category).with_company(
            cls.company
        ).property_stock_revaluation_account = cls.category_revaluation_account

    def test_new_date_of_a_cost_update(self):
        """10 in stock, cost 10 -> 12 on 3 January, 5 received on 5 January: the
        update moved to 6 January revalues 15, on that date."""
        product = self._create_product("Standard Moved", 10.0)
        self._receive(product, 10.0, self.COST_DATE)
        self._set_cost(product, 12.0, self.REVALUATION_DATE)
        product_value = self._last_value(product)
        move = self._assert_revaluation_move(
            product_value,
            20.0,
            self.category_revaluation_account,
            at_date=date(2026, 1, 3),
        )
        self._receive(product, 5.0, fields.Datetime.to_datetime("2026-01-05 08:00:00"))

        product_value.date = fields.Datetime.to_datetime("2026-01-06 08:00:00")

        self.assertEqual(product_value.revaluation_amount, 30.0)
        self.assertEqual(
            self._assert_revaluation_move(
                product_value,
                30.0,
                self.category_revaluation_account,
                at_date=date(2026, 1, 6),
            ),
            move,
            "The entry should be updated, not replaced.",
        )

    def test_new_date_without_stock_deletes_the_entry(self):
        product = self._create_product("Standard Before Stock", 10.0)
        self._receive(product, 10.0, self.COST_DATE)
        self._set_cost(product, 12.0, self.REVALUATION_DATE)
        product_value = self._last_value(product)
        move = product_value.account_move_id
        self.assertTrue(move)

        product_value.date = fields.Datetime.to_datetime("2025-12-31 08:00:00")

        self.assertEqual(product_value.revaluation_amount, 0.0)
        self.assertFalse(product_value.account_move_id)
        self.assertFalse(move.exists())

    def test_update_older_than_the_revaluation_account(self):
        """A cost update made before the category had a revaluation account is
        left to the closing: no entry when Odoo syncs the entries later on
        (odoo/odoo#284174, on every write)."""
        category = self._create_category("Account Set Later")
        product = self._create_product("Updated Before", 10.0, 10.0, category=category)
        self._set_cost(product, 12.0, self.REVALUATION_DATE)
        product_value = self._last_value(product)
        # Drop the entry of Odoo, if it already posts one
        product_value.account_move_id = False
        self.assertEqual(product_value.revaluation_amount, 20.0)
        self._set_revaluation_account(self.category_revaluation_account, category)
        left_to_odoo = []

        with patch.object(
            StandardProductValue,
            "action_create_or_update_account_moves",
            lambda records: left_to_odoo.extend(records.ids),
            create=True,
        ):
            product_value.action_create_or_update_account_moves()

        self.assertFalse(product_value.account_move_id)
        self.assertFalse(left_to_odoo)

    @skipUnless(ODOO_POSTS_PRODUCT_VALUES, "Odoo does not replay an edited value")
    def test_new_cost_of_a_move_correction(self):
        """10 received at 10, corrected to 120, then to 14 a unit: the entry
        follows the inventory value, 140 - 100."""
        product = self._create_product("FIFO Edited", 10.0, category=self.fifo_category)
        receipt = self._receive(product, 10.0, self.COST_DATE, unit_cost=10.0)
        product_value = self.ProductValue.create(
            {"move_id": receipt.id, "value": 120.0}
        )
        move = product_value.account_move_id

        product_value.new_cost = 14.0

        self.assertAlmostEqual(product.total_value, 140.0)
        self.assertEqual(product_value.revaluation_amount, 40.0)
        self.assertEqual(
            self._assert_revaluation_move(
                product_value, 40.0, self.category_revaluation_account
            ),
            move,
        )

    @skipUnless(ODOO_POSTS_PRODUCT_VALUES, "Odoo posts no entry of its own")
    def test_real_time_without_revaluation_account_is_left_to_odoo(self):
        """Without revaluation account Odoo posts its own entry (stock
        variation); this module adds none."""
        real_time_category = self._create_category("Real Time Without Account")
        real_time_category.property_valuation = "real_time"
        product = self._create_product(
            "Real Time Standard", 10.0, category=real_time_category
        )
        self._receive(product, 10.0, self.COST_DATE)

        self._set_cost(product, 12.0, self.REVALUATION_DATE)

        entry = self._last_value(product).account_move_id
        self.assertTrue(entry)
        self.assertNotIn(self.category_revaluation_account, entry.line_ids.account_id)
