# Copyright 2026 360ERP (<https://www.360erp.com>)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).

from odoo import fields
from odoo.tests import tagged

from .common import TestStockValuationClosingCommon


@tagged("post_install", "-at_install")
class TestClosingPerProduct(TestStockValuationClosingCommon):
    """With the setting on, each closing line carries a product. The totals
    per account stay those of the standard closing."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.no_product = cls.env["product.product"]

    def _assert_same_totals(self, get_aml_vals):
        """The setting changes the split of the lines, never the totals."""
        self._set_closing_per_product(False)
        standard_vals = get_aml_vals()
        self.assertFalse(
            any(vals.get("product_id") for vals in standard_vals),
            "Without the setting the closing lines have no product.",
        )
        self._set_closing_per_product(True)
        per_product_vals = get_aml_vals()
        self.assertEqual(
            self._balance_by_account(per_product_vals),
            self._balance_by_account(standard_vals),
            "The totals per account should be the same with and without the setting.",
        )
        self._assert_balanced(per_product_vals)
        return per_product_vals

    def test_request_example(self):
        """A: 1000 in stock, 900 booked. B: 500 in stock, 550 booked."""
        product_a = self._create_product("Product A", 10.0, 100.0)
        product_b = self._create_product("Product B", 10.0, 50.0)
        self._post_entry(
            [
                (self.stock_valuation_account, 900.0, product_a),
                (self.stock_valuation_account, 550.0, product_b),
            ]
        )

        aml_vals = self._assert_same_totals(self._get_closing_aml_vals)

        self.assertEqual(
            self._balance_by_product(aml_vals, self.stock_valuation_account),
            {product_a.id: 100.0, product_b.id: -50.0},
            "Each product should be corrected on its own line, without a line "
            "for the rest.",
        )
        self.assertEqual(
            self._balance_by_product(aml_vals, self.stock_variation_account),
            {product_a.id: -100.0, product_b.id: 50.0},
        )
        self.assertEqual(self._balance(aml_vals, self.stock_valuation_account), 50.0)

    def test_history_without_product(self):
        """Journal items without product are corrected on a line without product,
        and a second closing has nothing left to correct."""
        product = self._create_product("Product History", 10.0, 100.0)
        self._post_entry(
            [
                (self.stock_valuation_account, 600.0, self.no_product),
                (self.stock_valuation_account, 300.0, product),
            ]
        )

        aml_vals = self._assert_same_totals(self._get_closing_aml_vals)

        self.assertEqual(
            self._balance_by_product(aml_vals, self.stock_valuation_account),
            {product.id: 700.0, False: -600.0},
            "The product should get its whole value, the history without "
            "product should be cleared on a line without product.",
        )

        closing = self._close()
        self.assertEqual(
            self._move_balance(closing, self.stock_valuation_account), 100.0
        )
        self.assertEqual(
            self._balance_by_product(
                self._get_closing_aml_vals(), self.stock_valuation_account
            ),
            {},
            "After a closing per product, a new closing has nothing to correct.",
        )

    def test_product_without_quantity(self):
        """A product with no stock left still gets its balance cleared."""
        product = self._create_product("Product Sold Out", 10.0)
        self._post_entry([(self.stock_valuation_account, 80.0, product)])

        aml_vals = self._assert_same_totals(self._get_closing_aml_vals)

        self.assertEqual(
            self._balance_by_product(aml_vals, self.stock_valuation_account),
            {product.id: -80.0},
        )

    def test_mixed_history(self):
        """Products with and without balance next to history without product."""
        product_a = self._create_product("Product Mixed A", 10.0, 100.0)
        product_b = self._create_product("Product Mixed B", 5.0, 20.0)
        product_c = self._create_product("Product Mixed C", 7.0)
        self._post_entry(
            [
                (self.stock_valuation_account, 250.0, self.no_product),
                (self.stock_valuation_account, 900.0, product_a),
                (self.stock_valuation_account, 35.0, product_c),
            ]
        )

        aml_vals = self._assert_same_totals(self._get_closing_aml_vals)

        self.assertEqual(
            self._balance_by_product(aml_vals, self.stock_valuation_account),
            {
                product_a.id: 100.0,
                product_b.id: 100.0,
                product_c.id: -35.0,
                False: -250.0,
            },
        )

    def test_revaluation_entry_nets_its_own_product(self):
        """The revaluation entry carries its product: only the stock variation
        of the stock never closed is left, per product."""
        product_a = self._create_product("Product Revalued", 10.0, 10.0)
        product_b = self._create_product("Product Not Revalued", 10.0, 10.0)
        self._set_revaluation_account(self.category_revaluation_account)
        self._set_cost(product_a, 15.0, self.REVALUATION_DATE)
        self._assert_revaluation_move(
            self._last_value(product_a),
            50.0,
            self.category_revaluation_account,
            at_date=self.REVALUATION_DATE.date(),
        )

        aml_vals = self._assert_same_totals(self._get_closing_aml_vals)

        self.assertFalse(
            self._balance_by_product(aml_vals, self.category_revaluation_account)
        )
        self.assertEqual(
            self._balance_by_product(aml_vals, self.stock_variation_account),
            {product_a.id: -100.0, product_b.id: -100.0},
            "The cost update should not reach stock variation.",
        )
        self.assertEqual(
            self._balance_by_product(aml_vals, self.stock_valuation_account),
            {product_a.id: 100.0, product_b.id: 100.0},
        )

    def test_revaluation_after_a_closing(self):
        """After a closing, a revaluation leaves nothing for the next closing,
        with the setting on and off."""
        product_a = self._create_product("Product Revalued Later", 10.0, 10.0)
        product_b = self._create_product("Product Not Revalued Later", 10.0, 10.0)
        self._set_revaluation_account(self.category_revaluation_account)
        self._set_closing_per_product()
        self._close()

        self._set_cost(product_a, 15.0, fields.Datetime.now())

        self._assert_revaluation_move(
            self._last_value(product_a), 50.0, self.category_revaluation_account
        )
        self.assertEqual(
            self._assert_same_totals(self._get_closing_aml_vals),
            [],
            "No revaluation and no stock variation line for the cost update.",
        )
        accounting = self.company._get_inventory_accounting_value_per_product(
            self.stock_valuation_account
        )
        self.assertEqual(
            {product.id: balance for (__, product), balance in accounting.items()},
            {product_a.id: 150.0, product_b.id: 100.0},
            "The balance of each product should be its inventory value.",
        )

    def test_category_without_revaluation_account(self):
        """Without revaluation account the cost update posts no entry and goes
        to the variation line of the product at the closing."""
        product = self._create_product("Product No Revaluation Account", 10.0, 10.0)
        self._set_closing_per_product()
        self._close()

        self._set_cost(product, 15.0, fields.Datetime.now())

        self.assertFalse(self._last_value(product).account_move_id)
        aml_vals = self._assert_same_totals(self._get_closing_aml_vals)
        self.assertEqual(
            self._balance_by_product(aml_vals, self.stock_variation_account),
            {product.id: -50.0},
        )
        self.assertEqual(
            self._balance(aml_vals, self.category_revaluation_account), 0.0
        )

    def test_location_reclassification(self):
        """Moves to an inventory loss location with its own account."""
        inventory_account = self._use_inventory_location_accounting()
        product_a = self._create_product("Product Loss A", 10.0)
        product_b = self._create_product("Product Loss B", 4.0)
        self._receive(product_a, 10.0, self.COST_DATE)
        self._receive(product_b, 10.0, self.COST_DATE)
        self._make_out_move(product_a, 2.0, location_dest_id=self.inventory_location.id)
        self._make_out_move(product_b, 5.0, location_dest_id=self.inventory_location.id)
        self._post_entry([(self.stock_valuation_account, 30.0, self.no_product)])

        aml_vals = self._assert_same_totals(self._get_full_closing_aml_vals)

        location_balances = self._balance_by_product(aml_vals, inventory_account)
        self.assertEqual(
            set(location_balances),
            {product_a.id, product_b.id},
            "The reclassification lines should be per product.",
        )
        self.assertEqual(
            {key: abs(balance) for key, balance in location_balances.items()},
            {product_a.id: 20.0, product_b.id: 20.0},
        )
        self.assertEqual(
            self._balance_by_product(aml_vals, self.stock_valuation_account),
            {product_a.id: 80.0, product_b.id: 20.0, False: -30.0},
            "After the closing each product should carry its inventory value on "
            "the valuation account.",
        )

    def test_continental_variation(self):
        """A valuation account with a variation and an expense account."""
        stock_expense_account = self._create_account("Stock Expense", "XEXP002")
        self.stock_valuation_account.account_stock_expense_id = stock_expense_account
        product_a = self._create_product("Product Continental A", 10.0, 100.0)
        product_b = self._create_product("Product Continental B", 10.0, 50.0)
        self._post_entry([(self.stock_valuation_account, 40.0, self.no_product)])

        aml_vals = self._assert_same_totals(self._get_full_closing_aml_vals)

        self.assertEqual(
            self._balance_by_product(aml_vals, stock_expense_account),
            {product_a.id: -1000.0, product_b.id: -500.0, False: 80.0},
        )
        self.assertEqual(
            self._balance_by_product(aml_vals, self.stock_variation_account),
            {False: -40.0},
            "The variation of each product should be moved to the expense "
            "account on a line of that product.",
        )
