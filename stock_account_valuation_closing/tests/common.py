# Copyright 2026 360ERP (<https://www.360erp.com>)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).

from collections import defaultdict
from unittest.mock import patch

from odoo import Command, fields

from odoo.addons.stock_account.tests.common import TestStockValuationCommon


class TestStockValuationClosingCommon(TestStockValuationCommon):
    """Dedicated accounts and helpers to build stock closings.

    The test company comes from TestStockValuationCommon: its own products
    have no stock, so only the products created here reach the accounts below.
    """

    # Master data (products, accounts, defaults) is set up by the tests: run as admin.
    _test_user_groups = None

    COST_DATE = fields.Datetime.to_datetime("2026-01-01 08:00:00")
    CLOSING_DATE = fields.Datetime.to_datetime("2026-01-02 08:00:00")
    REVALUATION_DATE = fields.Datetime.to_datetime("2026-01-03 08:00:00")
    DELIVERY_DATE = fields.Datetime.to_datetime("2026-01-04 08:00:00")

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.tz = "Europe/Amsterdam"
        cls.AccountAccount = cls.env["account.account"]
        cls.ProductValue = cls.env["product.value"]
        cls.StockQuant = cls.env["stock.quant"]

        cls.expense_account = cls._create_account("Test Expense Account", "XEXP001")
        cls.stock_valuation_account = cls._create_account(
            "Test Stock Valuation Account", "XVAL001", "asset_current"
        )
        cls.stock_variation_account = cls._create_account(
            "Test Stock Variation Account", "XVAR001"
        )
        cls.category_revaluation_account = cls._create_account(
            "Category Revaluation Account", "XREV001"
        )
        cls.second_revaluation_account = cls._create_account(
            "Second Revaluation Account", "XREV003"
        )
        cls.company_revaluation_account = cls._create_account(
            "Company Revaluation Account", "XREV002"
        )
        cls.stock_valuation_account.account_stock_variation_id = (
            cls.stock_variation_account
        )

        cls.category = cls._create_category("Revaluation Category")

    @classmethod
    def _create_account(cls, name, code, account_type="expense"):
        vals = {"name": name, "code": code, "account_type": account_type}
        if "create_asset" in cls.AccountAccount._fields:
            vals["create_asset"] = "no"
        return cls.AccountAccount.create(vals)

    @classmethod
    def _create_category(cls, name, cost_method="standard"):
        return cls.env["product.category"].create(
            {
                "name": name,
                "property_valuation": "periodic",
                "property_cost_method": cost_method,
                "property_account_expense_categ_id": cls.expense_account.id,
                "property_stock_valuation_account_id": cls.stock_valuation_account.id,
            }
        )

    def _create_product(self, name, cost, quantity=0.0, category=None, **vals):
        """Storable product with a cost set at COST_DATE (before the closing)."""
        product = self.env["product.product"].create(
            {
                "name": name,
                "is_storable": True,
                "uom_id": self.uom.id,
                "categ_id": (category or self.category).id,
                **vals,
            }
        )
        self._set_cost(product, cost, self.COST_DATE)
        if quantity:
            self.StockQuant._update_available_quantity(
                product, self.stock_location, quantity
            )
        return product

    def _set_cost(self, product, cost, at_datetime):
        """Manual cost update, dated ``at_datetime``."""
        product = product.with_company(self.company)
        old_price = {product: product.standard_price}
        product.with_context(disable_auto_revaluation=True).standard_price = cost
        product._change_standard_price(old_price, valuation_date=at_datetime)

    def _set_revaluation_account(self, account, category=None):
        (category or self.category).with_company(self.company).write(
            {"property_stock_revaluation_account": account.id}
        )

    def _closing_date_patch(self, closing_date):
        return patch.object(
            type(self.company),
            "_get_last_closing_date",
            lambda company: closing_date,
        )

    def _set_closing_per_product(self, active=True):
        self.company.stock_closing_per_product = active

    def _get_closing_aml_vals(self, at_date=None):
        """Revaluation and stock variation lines of the closing."""
        company = self.company.with_context(allowed_company_ids=self.company.ids)
        return company._get_stock_valuation_account_vals(at_date)

    def _get_full_closing_aml_vals(self, at_date=None):
        """All lines of the closing: location, variation and continental lines."""
        company = self.company.with_context(allowed_company_ids=self.company.ids)
        return company._action_close_stock_valuation(at_date=at_date)

    def _post_entry(self, lines, counterpart_account=None, date=None):
        """Posted entry with ``lines`` as (account, balance, product) tuples."""
        journal = self.env["account.journal"].search(
            [("type", "=", "general"), ("company_id", "=", self.company.id)], limit=1
        )
        line_vals = [
            {
                "name": "Test",
                "account_id": account.id,
                "balance": balance,
                "product_id": product.id,
            }
            for account, balance, product in lines
        ]
        line_vals.append(
            {
                "name": "Test counterpart",
                "account_id": (counterpart_account or self.expense_account).id,
                "balance": -sum(vals["balance"] for vals in line_vals),
            }
        )
        move = self.env["account.move"].create(
            {
                "move_type": "entry",
                "journal_id": journal.id,
                "date": date or self.company._get_company_today(),
                "line_ids": [Command.create(vals) for vals in line_vals],
            }
        )
        move.action_post()
        return move

    def _balance(self, aml_vals_list, account):
        return sum(
            vals["balance"]
            for vals in aml_vals_list
            if vals["account_id"] == account.id
        )

    def _balance_by_product(self, aml_vals_list, account):
        """{product id or False: balance} of the lines on ``account``."""
        balances = defaultdict(float)
        for vals in aml_vals_list:
            if vals["account_id"] == account.id:
                balances[vals.get("product_id") or False] += vals["balance"]
        return {key: balance for key, balance in balances.items() if balance}

    def _balance_by_account(self, aml_vals_list):
        balances = defaultdict(float)
        for vals in aml_vals_list:
            balances[vals["account_id"]] += vals["balance"]
        return {key: round(balance, 2) for key, balance in balances.items() if balance}

    def _assert_balanced(self, aml_vals_list):
        self.assertAlmostEqual(
            sum(vals["balance"] for vals in aml_vals_list),
            0.0,
            msg="The closing entry should always be balanced.",
        )

    def _last_value(self, product):
        return self.ProductValue.search(
            [("product_id", "=", product.id)], order="id desc", limit=1
        )

    def _revaluation_lines(self, product_value):
        """(account, product, balance) of the lines of the entry of a revaluation."""
        return {
            (line.account_id, line.product_id, line.balance)
            for line in product_value.account_move_id.line_ids
        }

    def _assert_revaluation_move(
        self,
        product_value,
        amount,
        revaluation_account,
        at_date=None,
        company=None,
        valuation_account=None,
    ):
        """The revaluation posted its own entry: stock valuation against the
        revaluation account, both lines with the product."""
        company = company or self.company
        move = product_value.account_move_id
        self.assertTrue(move, "The revaluation should post its own entry.")
        self.assertEqual(move.state, "posted")
        self.assertEqual(move.move_type, "entry")
        self.assertEqual(move.company_id, company)
        self.assertEqual(move.journal_id, company.account_stock_journal_id)
        self.assertFalse(move.inventory_closing)
        self.assertEqual(move.ref, f"Revaluation: {product_value.description}")
        self.assertEqual(move.product_value_id, product_value)
        self.assertEqual(
            move.date,
            at_date or company._get_company_today(),
            "The entry should be dated at the change.",
        )
        product = product_value.product_id
        self.assertEqual(
            self._revaluation_lines(product_value),
            {
                (valuation_account or self.stock_valuation_account, product, amount),
                (revaluation_account, product, -amount),
            },
        )
        return move

    def _move_balance(self, move, account):
        return sum(line.balance for line in move.line_ids if line.account_id == account)

    def _receive(self, product, quantity, at_datetime, unit_cost=None):
        """Validated receipt, backdated to ``at_datetime``."""
        move = self._make_in_move(product, quantity, unit_cost=unit_cost)
        move.date = at_datetime
        return move

    def _deliver(self, product, quantity, at_datetime):
        """Validated delivery, backdated to ``at_datetime``."""
        move = self._make_out_move(product, quantity)
        move.date = at_datetime
        return move
