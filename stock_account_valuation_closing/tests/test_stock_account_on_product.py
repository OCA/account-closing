# Copyright 2026 360ERP (<https://www.360erp.com>)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).

from datetime import date

from odoo import fields
from odoo.tests import tagged

from odoo.addons.stock_account.tests.common import TestStockValuationCommon

AGGREGATES = [
    "__count",
    "total_value:sum",
    "total_value:sum_currency",
    "company_currency_id:array_agg_distinct",
]


@tagged("post_install", "-at_install")
class TestStockAccountOnProduct(TestStockValuationCommon):
    """Stock Account column and group totals in Inventory > Reporting > Stock."""

    # Master data (accounts, category properties) is set up by the tests.
    _test_user_groups = None

    RECEIPT_DATE = fields.Datetime.to_datetime("2026-01-05 08:00:00")
    LATE_RECEIPT_DATE = fields.Datetime.to_datetime("2026-01-10 08:00:00")

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.tz = "Europe/Amsterdam"
        cls.account_a = cls._create_account("Stock Account A", "XSVA01")
        cls.account_b = cls._create_account("Stock Account B", "XSVB01")
        cls.account_parent = cls._create_account("Stock Account Parent", "XSVP01")
        cls.categ_a = cls._create_category("Category A", cls.account_a)
        cls.categ_b = cls._create_category("Category B", cls.account_b)

    @classmethod
    def _create_account(cls, name, code, company=None):
        account = (
            cls.env["account.account"]
            .with_company(company or cls.company)
            .create({"name": name, "code": code, "account_type": "asset_current"})
        )
        account.account_stock_variation_id = cls.account_stock_variation
        return account

    @classmethod
    def _create_category(cls, name, account=None, cost_method="average", **vals):
        if account:
            vals["property_stock_valuation_account_id"] = account.id
        return cls.env["product.category"].create(
            {
                "name": name,
                "property_valuation": "periodic",
                "property_cost_method": cost_method,
                **vals,
            }
        )

    def _create_product(self, name, category, **vals):
        return self.env["product.product"].create(
            {
                "name": name,
                "is_storable": True,
                "uom_id": self.uom.id,
                "categ_id": category.id,
                **vals,
            }
        )

    def _receive(self, product, quantity, unit_cost, at_datetime=None, company=None):
        move = self._make_in_move(
            product, quantity, unit_cost=unit_cost, company=company
        )
        move.date = at_datetime or self.RECEIPT_DATE
        return move

    def _deliver(self, product, quantity, at_datetime):
        move = self._make_out_move(product, quantity)
        move.date = at_datetime
        return move

    def _read_groups(self, products, groupby, **context):
        context.setdefault("allowed_company_ids", self.company.ids)
        return (
            self.env["product.product"]
            .with_context(**context)
            .web_read_group(
                [("id", "in", products.ids)],
                groupby,
                AGGREGATES,
                limit=80,
                auto_unfold=True,
            )["groups"]
        )

    def _groups_by_account(self, products, **context):
        groups = self._read_groups(products, ["stock_valuation_account_id"], **context)
        return {group["stock_valuation_account_id"][0]: group for group in groups}

    def _closing_account(self, product, company=None):
        self.env.cr.cache.pop("account_product_accounts", None)
        product = product.with_company(company or self.company)
        return product._get_product_accounts()["stock_valuation"]

    def _setup_two_accounts(self):
        product_a1 = self._create_product("A1", self.categ_a)
        product_a2 = self._create_product("A2", self.categ_a)
        product_b1 = self._create_product("B1", self.categ_b)
        self._receive(product_a1, 5, 10.0)
        self._receive(product_a2, 3, 20.0)
        self._receive(product_b1, 4, 30.0)
        return product_a1 | product_a2 | product_b1

    def test_fields_get(self):
        fields = self.env["product.product"].fields_get(
            ["total_value", "stock_valuation_account_id"],
            ["aggregator", "groupable"],
        )
        self.assertEqual(fields["total_value"]["aggregator"], "sum")
        self.assertTrue(fields["stock_valuation_account_id"]["groupable"])

    def test_grouped_totals(self):
        products = self._setup_two_accounts()
        by_account = self._groups_by_account(products)

        self.assertEqual(set(by_account), {self.account_a.id, self.account_b.id})
        group_a = by_account[self.account_a.id]
        group_b = by_account[self.account_b.id]
        self.assertEqual(group_a["__count"], 2)
        self.assertEqual(group_b["__count"], 1)
        self.assertAlmostEqual(group_a["total_value:sum"], 110.0)
        self.assertAlmostEqual(group_a["total_value:sum_currency"], 110.0)
        self.assertAlmostEqual(group_b["total_value:sum"], 120.0)
        self.assertEqual(
            group_a["company_currency_id:array_agg_distinct"],
            self.company.currency_id.ids,
        )
        for product in products:
            self.assertEqual(
                product.stock_valuation_account_id, self._closing_account(product)
            )

    def test_search_on_stock_account(self):
        products = self._setup_two_accounts()
        found = self.env["product.product"].search(
            [
                ("id", "in", products.ids),
                ("stock_valuation_account_id", "=", self.account_a.id),
            ]
        )
        self.assertEqual(found.mapped("name"), ["A1", "A2"])

    def test_company_fallback(self):
        category = self._create_category("No Account")
        product = self._create_product("Fallback", category)
        self._receive(product, 2, 15.0)

        company_account = self.company.account_stock_valuation_id
        self.assertTrue(company_account)
        self.assertEqual(self._closing_account(product), company_account)
        self.assertEqual(product.stock_valuation_account_id, company_account)
        by_account = self._groups_by_account(product)
        self.assertEqual(list(by_account), company_account.ids)
        self.assertAlmostEqual(by_account[company_account.id]["total_value:sum"], 30.0)

    def test_parent_hierarchy(self):
        """A category explicitly emptied takes the account of its parent; a
        category left untouched takes the company default (as the closing)."""
        parent = self._create_category("Parent", self.account_parent)
        child = self._create_category("Child", parent_id=parent.id)
        child.property_stock_valuation_account_id = False
        grandchild = self._create_category("Grandchild", parent_id=child.id)
        sub_child = self._create_category("Sub Child", parent_id=parent.id)

        product_child = self._create_product("Child", child)
        product_grandchild = self._create_product("Grandchild", grandchild)
        product_sub_child = self._create_product("Sub Child", sub_child)
        products = product_child | product_grandchild | product_sub_child

        company_account = self.company.account_stock_valuation_id
        expected = {
            product_child: self.account_parent,
            product_grandchild: company_account,
            product_sub_child: company_account,
        }
        for product, account in expected.items():
            self.assertEqual(self._closing_account(product), account)
            self.assertEqual(product.stock_valuation_account_id, account)

        groups = self._read_groups(products, ["stock_valuation_account_id"])
        grouped = {
            group["stock_valuation_account_id"][0]: group["__count"] for group in groups
        }
        self.assertEqual(grouped, {self.account_parent.id: 1, company_account.id: 2})

    def test_two_companies(self):
        other = self.other_company
        account_other = self._create_account("Stock Account Other", "XSVO01", other)
        category = self._create_category("Shared", self.account_a)
        category.with_company(other).write(
            {
                "property_cost_method": "average",
                "property_stock_valuation_account_id": account_other.id,
            }
        )
        product = self._create_product("Shared Product", category)
        self._receive(product, 2, 10.0)
        self._receive(product, 3, 50.0, company=other)

        by_account = self._groups_by_account(product)
        self.assertEqual(list(by_account), self.account_a.ids)
        self.assertAlmostEqual(by_account[self.account_a.id]["total_value:sum"], 20.0)

        by_account = self._groups_by_account(product, allowed_company_ids=other.ids)
        self.assertEqual(list(by_account), account_other.ids)
        self.assertAlmostEqual(by_account[account_other.id]["total_value:sum"], 150.0)
        self.assertEqual(
            by_account[account_other.id]["company_currency_id:array_agg_distinct"],
            other.currency_id.ids,
        )
        self.assertEqual(
            product.with_company(other).stock_valuation_account_id, account_other
        )
        self.assertEqual(self._closing_account(product, other), account_other)

    def test_at_date(self):
        products = self._setup_two_accounts()
        product_b1 = products.filtered(lambda p: p.name == "B1")
        self._receive(product_b1, 2, 30.0, self.LATE_RECEIPT_DATE)

        for to_date, value_a, value_b in (
            ("2026-01-01", 0.0, 0.0),
            ("2026-01-07", 110.0, 120.0),
            ("2026-01-10", 110.0, 180.0),
        ):
            by_account = self._groups_by_account(products, to_date=to_date)
            self.assertAlmostEqual(
                by_account[self.account_a.id]["total_value:sum"], value_a, msg=to_date
            )
            self.assertAlmostEqual(
                by_account[self.account_b.id]["total_value:sum"], value_b, msg=to_date
            )

    def test_multi_level_grouping(self):
        products = self._setup_two_accounts()
        categ_a2 = self._create_category("Category A2", self.account_a)
        product_a3 = self._create_product("A3", categ_a2)
        self._receive(product_a3, 1, 40.0)
        products |= product_a3

        groups = self._read_groups(products, ["stock_valuation_account_id", "categ_id"])
        group_a = next(
            g for g in groups if g["stock_valuation_account_id"][0] == self.account_a.id
        )
        self.assertAlmostEqual(group_a["total_value:sum"], 150.0)
        subgroups = {
            g["categ_id"][0]: g["total_value:sum"]
            for g in group_a["__groups"]["groups"]
        }
        self.assertEqual(subgroups, {self.categ_a.id: 110.0, categ_a2.id: 40.0})

    def test_closing_parity(self):
        """After the closing at d, the total per account at d equals its balance."""
        products = self.env["product.product"]
        accounts = self.env["account.account"]
        for index, cost_method in enumerate(("standard", "fifo", "average")):
            for valuation in ("periodic", "real_time"):
                account = self._create_account(
                    f"Stock {cost_method} {valuation}", f"XSVC{index}{valuation[0]}"
                )
                category = self._create_category(
                    f"{cost_method} {valuation}",
                    account,
                    cost_method=cost_method,
                    property_valuation=valuation,
                )
                product = self._create_product(
                    f"{cost_method} {valuation}", category, standard_price=12.0
                )
                self._receive(product, 10, 12.0)
                self._receive(
                    product, 5, 18.0, fields.Datetime.to_datetime("2026-01-06 08:00:00")
                )
                self._deliver(
                    product, 4, fields.Datetime.to_datetime("2026-01-07 08:00:00")
                )
                self._receive(
                    product, 7, 25.0, fields.Datetime.to_datetime("2026-01-20 08:00:00")
                )
                products |= product
                accounts |= account

        closing_date = date(2026, 1, 15)
        self._close(at_date=closing_date)

        by_account = self._groups_by_account(products, to_date="2026-01-15")
        balances = dict(
            self.env["account.move.line"]._read_group(
                [
                    ("account_id", "in", accounts.ids),
                    ("parent_state", "=", "posted"),
                    ("date", "<=", closing_date),
                ],
                ["account_id"],
                ["balance:sum"],
            )
        )
        for account in accounts:
            self.assertTrue(balances.get(account), account.name)
            self.assertAlmostEqual(
                by_account[account.id]["total_value:sum"],
                balances[account],
                msg=account.name,
            )
