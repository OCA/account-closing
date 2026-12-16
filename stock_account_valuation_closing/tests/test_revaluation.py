# Copyright 2025 360ERP (<https://www.360erp.com>)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).

from datetime import date

from freezegun import freeze_time

from odoo import fields
from odoo.tests import tagged

from .common import TestStockValuationClosingCommon


@tagged("post_install", "-at_install")
class TestRevaluation(TestStockValuationClosingCommon):
    """Each cost update posts its own entry on the revaluation account when it
    is made; the stock closing has no revaluation line."""

    def _assert_no_revaluation_in_closing(self, aml_vals, *accounts):
        for account in accounts or (self.category_revaluation_account,):
            self.assertEqual(
                self._balance(aml_vals, account),
                0.0,
                "The closing should have no revaluation line: the revaluation "
                "posted its own entry.",
            )

    # -------------------------------------------------------------------------
    # Entry of the revaluation
    # -------------------------------------------------------------------------

    def test_category_specific_account_is_used(self):
        product = self._create_product("Product Category Specific", 10.0, 10.0)
        self._set_revaluation_account(self.category_revaluation_account)

        self._set_cost(product, 15.0, self.REVALUATION_DATE)

        self._assert_revaluation_move(
            self._last_value(product),
            50.0,
            self.category_revaluation_account,
            at_date=date(2026, 1, 3),
        )
        aml_vals = self._get_closing_aml_vals()
        self._assert_no_revaluation_in_closing(aml_vals)
        self.assertEqual(
            self._balance(aml_vals, self.stock_variation_account),
            -100.0,
            "Only the stock that was never closed (10 x 10) should reach stock "
            "variation, not the cost update.",
        )
        self.assertEqual(self._balance(aml_vals, self.stock_valuation_account), 100.0)
        self._assert_balanced(aml_vals)

    def test_company_property_fallback_is_used(self):
        product = self._create_product("Product Company Fallback", 10.0, 10.0)
        self.env["ir.default"].set(
            "product.category",
            "property_stock_revaluation_account",
            self.company_revaluation_account.id,
            company_id=self.company.id,
        )

        self._set_cost(product, 15.0, self.REVALUATION_DATE)

        self._assert_revaluation_move(
            self._last_value(product),
            50.0,
            self.company_revaluation_account,
            at_date=date(2026, 1, 3),
        )
        aml_vals = self._get_closing_aml_vals()
        self._assert_no_revaluation_in_closing(
            aml_vals, self.company_revaluation_account
        )
        self.assertEqual(self._balance(aml_vals, self.stock_variation_account), -100.0)

    def test_without_revaluation_account_standard_behaviour(self):
        product = self._create_product("Product Without Account", 10.0, 10.0)

        self._set_cost(product, 15.0, self.REVALUATION_DATE)

        cost_update = self._last_value(product)
        self.assertEqual(cost_update.revaluation_amount, 50.0)
        self.assertFalse(
            cost_update.account_move_id,
            "Without a revaluation account no entry should be posted.",
        )
        aml_vals = self._get_closing_aml_vals()
        self.assertEqual(
            self._balance(aml_vals, self.stock_variation_account),
            -150.0,
            "Without a revaluation account the change should stay on the stock "
            "variation account, as in standard.",
        )
        self._assert_balanced(aml_vals)

    def test_category_cleared_with_a_company_fallback(self):
        """A category whose account is cleared does not use the company
        fallback: its revaluation stays on stock variation."""
        product = self._create_product("Product Cleared Account", 10.0, 10.0)
        self.env["ir.default"].set(
            "product.category",
            "property_stock_revaluation_account",
            self.company_revaluation_account.id,
            company_id=self.company.id,
        )
        self._set_revaluation_account(self.env["account.account"])
        self.assertFalse(
            self.category.with_company(self.company).property_stock_revaluation_account
        )

        self._set_cost(product, 15.0, self.REVALUATION_DATE)

        self.assertFalse(self._last_value(product).account_move_id)
        aml_vals = self._get_closing_aml_vals()
        self.assertEqual(self._balance(aml_vals, self.company_revaluation_account), 0.0)
        self.assertEqual(self._balance(aml_vals, self.stock_variation_account), -150.0)

    def test_cost_decrease_reverses_the_revaluation(self):
        product = self._create_product("Product Cost Decrease", 10.0, 10.0)
        self._set_revaluation_account(self.category_revaluation_account)

        self._set_cost(product, 8.0, self.REVALUATION_DATE)

        self._assert_revaluation_move(
            self._last_value(product),
            -20.0,
            self.category_revaluation_account,
            at_date=date(2026, 1, 3),
        )
        aml_vals = self._get_closing_aml_vals()
        self._assert_no_revaluation_in_closing(aml_vals)
        self.assertEqual(self._balance(aml_vals, self.stock_variation_account), -100.0)
        self.assertEqual(self._balance(aml_vals, self.stock_valuation_account), 100.0)

    def test_each_revaluation_posts_its_own_entry(self):
        second_category = self._create_category("Second Revaluation Category")
        first_product = self._create_product("Product One", 10.0, 10.0)
        second_product = self._create_product("Product Two", 20.0, 5.0)
        third_product = self._create_product(
            "Product Third", 10.0, 10.0, category=second_category
        )
        self._set_revaluation_account(self.category_revaluation_account)
        self._set_revaluation_account(
            self.second_revaluation_account, category=second_category
        )

        self._set_cost(first_product, 15.0, self.REVALUATION_DATE)
        self._set_cost(second_product, 22.0, self.REVALUATION_DATE)
        self._set_cost(third_product, 15.0, self.REVALUATION_DATE)

        first_move = self._assert_revaluation_move(
            self._last_value(first_product),
            50.0,
            self.category_revaluation_account,
            at_date=date(2026, 1, 3),
        )
        second_move = self._assert_revaluation_move(
            self._last_value(second_product),
            10.0,
            self.category_revaluation_account,
            at_date=date(2026, 1, 3),
        )
        self._assert_revaluation_move(
            self._last_value(third_product),
            50.0,
            self.second_revaluation_account,
            at_date=date(2026, 1, 3),
        )
        self.assertNotEqual(first_move, second_move)
        self._assert_no_revaluation_in_closing(
            self._get_closing_aml_vals(),
            self.category_revaluation_account,
            self.second_revaluation_account,
        )

    def test_real_time_product(self):
        real_time_category = self._create_category("Real Time Category")
        real_time_category.property_valuation = "real_time"
        self._set_revaluation_account(
            self.category_revaluation_account, category=real_time_category
        )
        product = self._create_product(
            "Product Real Time", 10.0, 10.0, category=real_time_category
        )

        self._set_cost(product, 12.0, self.REVALUATION_DATE)

        self._assert_revaluation_move(
            self._last_value(product),
            20.0,
            self.category_revaluation_account,
            at_date=date(2026, 1, 3),
        )
        self._assert_no_revaluation_in_closing(self._get_closing_aml_vals())

    def test_quantity_of_the_cost_update_date_is_used(self):
        """The quantity on hand when the cost changed, not the current one."""
        product = self._create_product("Product Sold After Revaluation", 10.0)
        self._receive(product, 10.0, self.COST_DATE, unit_cost=10.0)
        self._set_revaluation_account(self.category_revaluation_account)

        self._set_cost(product, 15.0, self.REVALUATION_DATE)
        self._deliver(product, 6.0, self.DELIVERY_DATE)

        self.assertEqual(product.with_company(self.company).qty_available, 4.0)
        self._assert_revaluation_move(
            self._last_value(product),
            50.0,
            self.category_revaluation_account,
            at_date=date(2026, 1, 3),
        )

    # -------------------------------------------------------------------------
    # Records without impact
    # -------------------------------------------------------------------------

    def test_move_value_correction_of_standard_cost(self):
        """A standard-cost product is valued at its cost: correcting the value of
        a move does not change the inventory value."""
        product = self._create_product("Product Move Correction", 10.0)
        move = self._receive(product, 10.0, self.COST_DATE, unit_cost=10.0)
        self._set_revaluation_account(self.category_revaluation_account)

        product_value = self.ProductValue.create(
            {
                "product_id": product.id,
                "move_id": move.id,
                "value": 200.0,
                "company_id": self.company.id,
                "date": self.REVALUATION_DATE,
            }
        )

        self.assertEqual(product_value.revaluation_amount, 0.0)
        self.assertFalse(product_value.account_move_id)

    def test_cost_update_of_a_lot_without_lot_valuation(self):
        product = self._create_product("Product Lot Update", 10.0, 10.0)
        self._set_revaluation_account(self.category_revaluation_account)
        lot = self.env["stock.lot"].create(
            {
                "product_id": product.id,
                "name": "LOT-REVALUATION",
                "company_id": self.company.id,
            }
        )

        product_value = self.ProductValue.create(
            {
                "product_id": product.id,
                "lot_id": lot.id,
                "value": 15.0,
                "company_id": self.company.id,
                "date": self.REVALUATION_DATE,
            }
        )

        self.assertEqual(
            product_value.revaluation_amount,
            0.0,
            "The product is not valuated per lot: the lot cost has no impact.",
        )
        self.assertFalse(product_value.account_move_id)

    def test_automatic_avco_cost_update_is_not_a_revaluation(self):
        avco_category = self._create_category("AVCO Category", cost_method="average")
        self._set_revaluation_account(
            self.second_revaluation_account, category=avco_category
        )
        product = self._create_product("Product AVCO", 10.0, category=avco_category)

        # An incoming move at another price recomputes the cost automatically.
        self._receive(product, 10.0, self.REVALUATION_DATE, unit_cost=12.0)

        self.assertFalse(
            self.env["account.move.line"].search(
                [("account_id", "=", self.second_revaluation_account.id)]
            ),
            "An automatic AVCO cost update is caused by a move, it should not "
            "reach the revaluation account.",
        )

    # -------------------------------------------------------------------------
    # Date of the entry
    # -------------------------------------------------------------------------

    def test_date_in_the_company_timezone(self):
        """22:30 UTC is 23:30 in Amsterdam (January 3rd), 23:30 UTC is 00:30
        on January 4th."""
        evening = self._create_product("Product Late Evening", 10.0, 10.0)
        night = self._create_product("Product After Midnight", 10.0, 10.0)
        self._set_revaluation_account(self.category_revaluation_account)

        self._set_cost(
            evening, 15.0, fields.Datetime.to_datetime("2026-01-03 22:30:00")
        )
        self._set_cost(night, 15.0, fields.Datetime.to_datetime("2026-01-03 23:30:00"))

        self.assertEqual(
            self._last_value(evening).account_move_id.date, date(2026, 1, 3)
        )
        self.assertEqual(self._last_value(night).account_move_id.date, date(2026, 1, 4))

    def test_closing_before_the_revaluation_does_not_include_it(self):
        product = self._create_product("Product Closed Before Update", 10.0, 10.0)
        self._set_revaluation_account(self.category_revaluation_account)

        self._set_cost(product, 15.0, self.REVALUATION_DATE)

        aml_vals = self._get_closing_aml_vals(at_date=date(2026, 1, 2))
        self._assert_no_revaluation_in_closing(aml_vals)
        self.assertEqual(
            self._balance(aml_vals, self.stock_valuation_account),
            100.0,
            "The closing of the day before the update values the stock at the "
            "old cost, without the entry of the update.",
        )

    @freeze_time("2026-02-10 10:00:00")
    def test_lock_date(self):
        """A revaluation dated in a locked period is posted in the first open
        period, as Odoo does for any entry (account.move._post)."""
        product = self._create_product("Product Locked Period", 10.0, 10.0)
        self._set_revaluation_account(self.category_revaluation_account)
        self.company.fiscalyear_lock_date = date(2026, 1, 31)

        self._set_cost(product, 15.0, self.REVALUATION_DATE)

        move = self._assert_revaluation_move(
            self._last_value(product),
            50.0,
            self.category_revaluation_account,
            at_date=date(2026, 2, 10),
        )
        self.assertGreater(move.date, self.company.fiscalyear_lock_date)

    # -------------------------------------------------------------------------
    # Full closing flow
    # -------------------------------------------------------------------------

    def test_closing_flow(self):
        """Closing, cost update, closing: the second closing has nothing left."""
        product = self._create_product("Product Closing Flow", 10.0, 10.0)
        self._set_revaluation_account(self.category_revaluation_account)

        with freeze_time("2026-01-05 10:00:00"):
            first_closing = self._close()
        self.assertEqual(
            self._move_balance(first_closing, self.stock_valuation_account), 100.0
        )

        with freeze_time("2026-01-06 10:00:00"):
            self._set_cost(product, 15.0, fields.Datetime.now())
            cost_update = self._last_value(product)
            self._assert_revaluation_move(
                cost_update,
                50.0,
                self.category_revaluation_account,
                at_date=date(2026, 1, 6),
            )
            self.assertFalse(
                self.company.action_close_stock_valuation(
                    auto_post=True, raise_error_if_closed=False
                ),
                "The entry of the cost update already holds the change: no "
                "revaluation and no stock variation line at the next closing.",
            )

    def test_multi_company(self):
        """The entry uses the company of the revaluation, its journal and its
        accounts, whatever the current company."""
        other = self.other_company
        self.env.user.company_ids |= other
        other_revaluation_account = self.AccountAccount.create(
            {
                "name": "Other Revaluation",
                "code": "XREV009",
                "account_type": "expense",
                "company_ids": other.ids,
            }
        )
        product = self._create_product("Product Two Companies", 10.0)
        self.category.with_company(
            other
        ).property_stock_revaluation_account = other_revaluation_account
        other_stock = self.env["stock.warehouse"].search(
            [("company_id", "=", other.id)], limit=1
        )
        self.StockQuant.with_company(other)._update_available_quantity(
            product.with_company(other), other_stock.lot_stock_id, 10.0
        )

        product_value = self.ProductValue.with_context(
            allowed_company_ids=(self.company | other).ids
        ).create(
            {
                "product_id": product.id,
                "old_cost": 0.0,
                "new_cost": 3.0,
                "value": 3.0,
                "company_id": other.id,
                "date": self.REVALUATION_DATE,
                "description": "Cost update in the other company",
            }
        )

        self._assert_revaluation_move(
            product_value,
            30.0,
            other_revaluation_account,
            at_date=date(2026, 1, 3),
            company=other,
            valuation_account=other.account_stock_valuation_id,
        )
