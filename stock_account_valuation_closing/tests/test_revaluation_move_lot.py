# Copyright 2026 360ERP (<https://www.360erp.com>)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).

from datetime import timedelta

from odoo import fields
from odoo.tests import new_test_user, tagged

from .common import TestStockValuationClosingCommon


@tagged("post_install", "-at_install")
class TestRevaluationMoveLot(TestStockValuationClosingCommon):
    """Value corrections of a stock move and cost changes of a lot post their
    impact on the inventory value on the revaluation account right away."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.fifo_category = cls._create_category("FIFO Category", cost_method="fifo")
        cls.avco_category = cls._create_category("AVCO Category", cost_method="average")
        (cls.category | cls.fifo_category | cls.avco_category).with_company(
            cls.company
        ).property_stock_revaluation_account = cls.category_revaluation_account

    @property
    def yesterday(self):
        return self.company._get_company_today() - timedelta(days=1)

    def _correct(self, move, value):
        """Adjust Valuation of a done move."""
        return self.ProductValue.create({"move_id": move.id, "value": value})

    def _create_lot_product(self, name, cost, category):
        product = self._create_product(
            name, cost, category=category, tracking="lot", lot_valuated=True
        )
        lot = self.env["stock.lot"].create(
            {"product_id": product.id, "name": "L1", "company_id": self.company.id}
        )
        self._make_in_move(product, 5.0, unit_cost=cost, lot_ids=[lot])
        return product, lot

    def _assert_closed(self):
        """The next closing (of today) has nothing: no revaluation, no stock
        variation."""
        # The closing is a new request: the cached inventory value of a product
        # does not depend on the cost of its lots.
        self.env.invalidate_all()
        today = self.company._get_company_today()
        self.assertEqual(
            [
                (vals["account_id"], vals.get("product_id"), vals["balance"])
                for vals in self._get_full_closing_aml_vals(today)
            ],
            [],
            "The revaluation entry already holds the change: the closing should "
            "have no revaluation and no stock variation line.",
        )

    # -------------------------------------------------------------------------
    # Move corrections
    # -------------------------------------------------------------------------

    def test_fifo_correction_in_stock(self):
        product = self._create_product(
            "FIFO In Stock", 10.0, category=self.fifo_category
        )
        move = self._receive(product, 10.0, self.COST_DATE, unit_cost=10.0)
        self._close()

        product_value = self._correct(move, 120.0)

        self.assertEqual(product_value.revaluation_amount, 20.0)
        self._assert_revaluation_move(
            product_value, 20.0, self.category_revaluation_account
        )
        self._assert_closed()

    def test_fifo_correction_partly_sold(self):
        """10 received at 10, 4 sold, receipt corrected to 120: 6 x 2 = 12."""
        product = self._create_product(
            "FIFO Partly Sold", 10.0, category=self.fifo_category
        )
        move = self._receive(product, 10.0, self.COST_DATE, unit_cost=10.0)
        self._deliver(product, 4.0, self.DELIVERY_DATE)

        first_closing = self._close(at_date=self.yesterday)
        self.assertEqual(
            self._move_balance(first_closing, self.stock_valuation_account), 60.0
        )

        product_value = self._correct(move, 120.0)

        self.assertEqual(product_value.revaluation_amount, 12.0)
        self._assert_revaluation_move(
            product_value, 12.0, self.category_revaluation_account
        )
        self._assert_closed()

    def test_fifo_correction_partly_sold_per_product(self):
        self._set_closing_per_product()
        product = self._create_product(
            "FIFO Partly Sold Per Product", 10.0, category=self.fifo_category
        )
        move = self._receive(product, 10.0, self.COST_DATE, unit_cost=10.0)
        self._deliver(product, 4.0, self.DELIVERY_DATE)
        self._close(at_date=self.yesterday)

        product_value = self._correct(move, 120.0)

        self._assert_revaluation_move(
            product_value, 12.0, self.category_revaluation_account
        )
        self._assert_closed()

    def test_avco_correction_with_prior_stock(self):
        """10 at 10 in stock, 10 received at 10, 4 sold, receipt corrected to 120.

        The average becomes 11, so the 16 left go from 160 to 176.
        """
        product = self._create_product(
            "AVCO Prior Stock", 10.0, category=self.avco_category
        )
        self._receive(
            product,
            10.0,
            fields.Datetime.to_datetime("2026-01-01 09:00:00"),
            unit_cost=10.0,
        )
        move = self._receive(
            product,
            10.0,
            fields.Datetime.to_datetime("2026-01-02 09:00:00"),
            unit_cost=10.0,
        )
        self._deliver(product, 4.0, fields.Datetime.to_datetime("2026-01-04 09:00:00"))
        self.assertAlmostEqual(product.total_value, 160.0)
        self._close()

        product_value = self._correct(move, 120.0)

        self.assertAlmostEqual(product.total_value, 176.0)
        self._assert_revaluation_move(
            product_value, 16.0, self.category_revaluation_account
        )
        self._assert_closed()

    def test_standard_cost_correction_has_no_impact(self):
        product = self._create_product("Standard Correction", 10.0)
        move = self._receive(product, 10.0, self.COST_DATE)
        self._close()

        product_value = self._correct(move, 200.0)

        self.assertEqual(product_value.revaluation_amount, 0.0)
        self.assertFalse(
            product_value.account_move_id,
            "A standard-cost product is valued at its cost: no revaluation.",
        )
        self._assert_closed()

    def test_correction_without_revaluation_account(self):
        """The correction then reaches stock variation at the closing."""
        self.fifo_category.with_company(
            self.company
        ).property_stock_revaluation_account = False
        product = self._create_product(
            "FIFO No Account", 10.0, category=self.fifo_category
        )
        move = self._receive(product, 10.0, self.COST_DATE, unit_cost=10.0)
        self._close()

        product_value = self._correct(move, 120.0)

        self.assertEqual(product_value.revaluation_amount, 20.0)
        self.assertFalse(product_value.account_move_id)
        aml_vals = self._get_closing_aml_vals()
        self.assertEqual(self._balance(aml_vals, self.stock_variation_account), -20.0)
        self.assertEqual(self._balance(aml_vals, self.stock_valuation_account), 20.0)

    def test_closing_dated_before_a_correction(self):
        """The correction is part of the inventory value from the date of its
        move, its entry is dated at the change: a closing dated before the
        change (made after it) puts it on stock variation, the next closing
        takes it back."""
        product = self._create_product(
            "FIFO Late Correction", 10.0, category=self.fifo_category
        )
        move = self._receive(product, 10.0, self.COST_DATE, unit_cost=10.0)
        product_value = self._correct(move, 120.0)
        self._assert_revaluation_move(
            product_value, 20.0, self.category_revaluation_account
        )

        closing = self._close(at_date=self.yesterday)
        self.assertEqual(
            self._move_balance(closing, self.stock_variation_account), -120.0
        )
        self.assertEqual(
            self._move_balance(closing, self.category_revaluation_account), 0.0
        )

        aml_vals = self._get_closing_aml_vals()
        self.assertEqual(self._balance(aml_vals, self.stock_variation_account), 20.0)
        self.assertEqual(self._balance(aml_vals, self.stock_valuation_account), -20.0)
        self.assertEqual(
            self._balance(aml_vals, self.category_revaluation_account), 0.0
        )

    def test_cost_update_after_a_closing_of_today(self):
        product = self._create_product("Standard Closed Today", 10.0, 10.0)
        self._close(at_date=self.company._get_company_today())

        self._set_cost(product, 12.0, fields.Datetime.now())

        self._assert_revaluation_move(
            self._last_value(product), 20.0, self.category_revaluation_account
        )
        self._assert_closed()

    # -------------------------------------------------------------------------
    # Lot cost changes
    # -------------------------------------------------------------------------

    def test_avco_lot_cost_change(self):
        product, lot = self._create_lot_product("AVCO Lot", 20.0, self.avco_category)
        self._close()

        lot.standard_price = 18.0

        product_value = self.ProductValue.search([("lot_id", "=", lot.id)])
        self.assertAlmostEqual(product.total_value, 90.0)
        self._assert_revaluation_move(
            product_value, -10.0, self.category_revaluation_account
        )
        self._assert_closed()

    def test_standard_lot_cost_change(self):
        product, lot = self._create_lot_product("Standard Lot", 20.0, self.category)
        self.assertFalse(self.ProductValue.search([("lot_id", "=", lot.id)]))
        self._close()

        lot.standard_price = 18.0

        product_value = self.ProductValue.search([("lot_id", "=", lot.id)])
        self.assertEqual(
            product_value.revaluation_amount,
            -10.0,
            "The cost change of a standard-cost lot should be recorded.",
        )
        self.assertAlmostEqual(product.total_value, 90.0)
        self._assert_revaluation_move(
            product_value, -10.0, self.category_revaluation_account
        )
        self._assert_closed()

    def test_avco_cost_change_of_several_lots(self):
        product, lot = self._create_lot_product("AVCO Lots", 20.0, self.avco_category)
        second_lot = self.env["stock.lot"].create(
            {"product_id": product.id, "name": "L2", "company_id": self.company.id}
        )
        self._make_in_move(product, 5.0, unit_cost=20.0, lot_ids=[second_lot])

        (lot | second_lot).standard_price = 18.0

        product_values = self.ProductValue.search(
            [("lot_id", "in", (lot | second_lot).ids)]
        )
        self.assertEqual(product_values.mapped("revaluation_amount"), [-10.0, -10.0])
        self.assertAlmostEqual(product.total_value, 180.0)
        for product_value in product_values:
            self._assert_revaluation_move(
                product_value, -10.0, self.category_revaluation_account
            )
        self.assertEqual(len(product_values.account_move_id), 2)

    def test_standard_lot_cost_change_keeps_the_values_of_the_moves(self):
        """The lot cost change is recorded without replaying the valuation: the
        moves of the other lots keep their value."""
        product = self._create_product(
            "Standard Lots", 10.0, tracking="lot", lot_valuated=True
        )
        lot_a, lot_b = self.env["stock.lot"].create(
            [
                {"product_id": product.id, "name": name, "company_id": self.company.id}
                for name in ("LA", "LB")
            ]
        )
        self._make_in_move(product, 10.0, unit_cost=10.0, lot_ids=[lot_a])
        self._make_in_move(product, 10.0, unit_cost=10.0, lot_ids=[lot_b])
        lot_b.standard_price = 20.0
        out_b = self._make_out_move(product, 4.0, lot_ids=[lot_b])
        out_a = self._make_out_move(product, 2.0, lot_ids=[lot_a])
        values = (out_a.value, out_b.value)
        self.assertEqual(values, (-20.0, -80.0))

        lot_a.standard_price = 15.0

        self.assertEqual((out_a.value, out_b.value), values)
        product_value = self.ProductValue.search([("lot_id", "=", lot_a.id)])
        self.assertEqual(product_value.revaluation_amount, 40.0)
        self.assertAlmostEqual(product.total_value, 8 * 15.0 + 6 * 20.0)
        self._assert_revaluation_move(
            product_value, 40.0, self.category_revaluation_account
        )

    # -------------------------------------------------------------------------
    # Users without accounting rights
    # -------------------------------------------------------------------------

    def test_stock_user_flows(self):
        """A stock manager without accounting rights adjusts a move valuation,
        changes a lot cost and a product cost: the entries are posted."""
        user = new_test_user(
            self.env,
            login="stock_valuation_stock_manager",
            groups="base.group_user,stock.group_stock_manager,product.group_product_manager",
            company_id=self.company.id,
            company_ids=self.company.ids,
        )
        self.assertFalse(user.has_group("account.group_account_readonly"))
        fifo_product = self._create_product(
            "FIFO Stock User", 10.0, category=self.fifo_category
        )
        move = self._receive(fifo_product, 10.0, self.COST_DATE, unit_cost=10.0)
        __, lot = self._create_lot_product(
            "AVCO Lot Stock User", 20.0, self.avco_category
        )
        product = self._create_product("Standard Stock User", 10.0, 10.0)
        self._close()

        correction = self.ProductValue.with_user(user).create(
            {"move_id": move.id, "value": 120.0}
        )
        lot.with_user(user).standard_price = 18.0
        product.with_user(user).standard_price = 12.0

        self._assert_revaluation_move(
            correction.with_env(self.env), 20.0, self.category_revaluation_account
        )
        self._assert_revaluation_move(
            self.ProductValue.search([("lot_id", "=", lot.id)]),
            -10.0,
            self.category_revaluation_account,
        )
        self._assert_revaluation_move(
            self._last_value(product), 20.0, self.category_revaluation_account
        )
        self._assert_closed()
