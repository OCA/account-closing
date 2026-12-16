# Copyright 2026 360ERP (<https://www.360erp.com>)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).

from odoo.tests import tagged

from .common import TestStockValuationClosingCommon


@tagged("post_install", "-at_install")
class TestValuationReportPerProduct(TestStockValuationClosingCommon):
    """The Inventory Valuation report with the "Per Product" toggle: a preview of
    the stock variation per product, as the closing per product would post it."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.no_product = cls.env["product.product"]

    def _report_data(self, per_product=False, date=False):
        report = self.env["account.stock.valuation.report"].with_company(self.company)
        return report.get_report_values(date=date, per_product=per_product)["data"]

    def _variation_line(self, data, account):
        lines = [
            line
            for line in data["stock_variation"]["lines"]
            if line["account_id"] == account.id
        ]
        self.assertEqual(len(lines), 1, "One stock variation line per account.")
        return lines[0]

    def _product_lines(self, data, account):
        """[(product id or False, balance)] under the line of ``account``."""
        return [
            (line["product_id"], line["debit"] - line["credit"])
            for line in self._variation_line(data, account).get("lines", [])
        ]

    def _totals(self, data):
        return {
            line["account_id"]: (line["debit"], line["credit"])
            for line in data["stock_variation"]["lines"]
        }

    def _create_request_example(self):
        """A: 1,000 in stock, 900 booked. B: 500 in stock, 550 booked. C: 200 in
        stock, nothing booked. 200 booked without product."""
        product_a = self._create_product("Report Product A", 10.0, 100.0)
        product_b = self._create_product("Report Product B", 10.0, 50.0)
        product_c = self._create_product("Report Product C", 20.0, 10.0)
        self._post_entry(
            [
                (self.stock_valuation_account, 900.0, product_a),
                (self.stock_valuation_account, 550.0, product_b),
                (self.stock_valuation_account, 200.0, self.no_product),
            ]
        )
        return product_a, product_b, product_c

    def test_toggle_off_unchanged(self):
        """Without the toggle the report keeps its standard data."""
        self._create_request_example()
        data = self._report_data()
        self.assertNotIn("stock_variation_per_product", data)
        for line in data["stock_variation"]["lines"]:
            self.assertEqual(set(line), {"account_id", "debit", "credit"})
        self.assertEqual(
            self._totals(data),
            {
                self.stock_valuation_account.id: (50.0, 0),
                self.stock_variation_account.id: (0, 50.0),
            },
        )

        data_on = self._report_data(per_product=True)
        self.assertEqual(set(data_on) - set(data), {"stock_variation_per_product"})
        self.assertEqual(self._totals(data_on), self._totals(data))
        for key in ("initial_balance", "ending_stock"):
            self.assertEqual(data_on[key]["value"], data[key]["value"])
        self.assertEqual(
            data_on["stock_variation"]["value"], data["stock_variation"]["value"]
        )

    def test_toggle_on(self):
        """Per product, largest amount first, then the line without product.
        Only the stock valuation account gets product lines."""
        product_a, product_b, product_c = self._create_request_example()
        moves_before = self.env["account.move"].search_count([])
        data = self._report_data(per_product=True)
        self.assertEqual(
            self.env["account.move"].search_count([]),
            moves_before,
            "The report is a preview: no entry should be created.",
        )
        self.assertTrue(data["stock_variation_per_product"])
        self.assertEqual(
            self._product_lines(data, self.stock_valuation_account),
            [
                (product_c.id, 200.0),
                (product_a.id, 100.0),
                (product_b.id, -50.0),
                (False, -200.0),
            ],
        )
        product_line = self._variation_line(data, self.stock_valuation_account)[
            "lines"
        ][0]
        self.assertEqual(product_line["display_name"], product_c.display_name)
        self.assertEqual(
            sum(
                balance
                for __, balance in self._product_lines(
                    data, self.stock_valuation_account
                )
            ),
            50.0,
            "The product lines should add up to the total of the account.",
        )
        self.assertNotIn(
            "lines", self._variation_line(data, self.stock_variation_account)
        )

    def test_same_as_closing(self):
        """The preview shows what the closing per product posts, with the
        setting on or off."""
        self._create_request_example()
        self._set_closing_per_product(True)
        closing_vals = self._get_closing_aml_vals()
        expected = self._balance_by_product(closing_vals, self.stock_valuation_account)
        for setting in (True, False):
            self._set_closing_per_product(setting)
            data = self._report_data(per_product=True)
            self.assertEqual(
                dict(self._product_lines(data, self.stock_valuation_account)),
                expected,
            )

    def test_inventory_loss_same_as_closing(self):
        """Moves to an inventory loss location with its own account: the report
        subtracts the reclassification per product, as the closing does."""
        self._use_inventory_location_accounting()
        product_a = self._create_product("Report Loss A", 10.0)
        product_b = self._create_product("Report Loss B", 4.0)
        self._receive(product_a, 10.0, self.COST_DATE)
        self._receive(product_b, 10.0, self.COST_DATE)
        self._make_out_move(product_a, 2.0, location_dest_id=self.inventory_location.id)
        self._make_out_move(product_b, 5.0, location_dest_id=self.inventory_location.id)
        self._post_entry([(self.stock_valuation_account, 30.0, self.no_product)])

        self._set_closing_per_product(True)
        variation_vals = [
            vals
            for vals in self._get_full_closing_aml_vals()
            if vals["name"].startswith("Closing: Stock Variation Global")
        ]
        data = self._report_data(per_product=True)
        self.assertEqual(
            dict(self._product_lines(data, self.stock_valuation_account)),
            self._balance_by_product(variation_vals, self.stock_valuation_account),
        )
        self.assertEqual(
            self._totals(data), self._totals(self._report_data()), "Same totals."
        )

    def test_every_line_has_its_account(self):
        """Each stock variation, initial balance and ending stock line has the
        name of its account, also the stock variation account. Without it the
        product lines hang under a line without name (request 1861)."""
        self._create_request_example()
        for per_product in (False, True):
            data = self._report_data(per_product=per_product)
            accounts_by_id = data["accounts_by_id"]
            account_ids = {
                line["account_id"] for line in data["stock_variation"]["lines"]
            }
            for key in ("initial_balance", "ending_stock"):
                account_ids |= set(data[key]["lines_by_account_id"])
            self.assertIn(self.stock_variation_account.id, account_ids)
            for account_id in account_ids:
                self.assertIn(account_id, accounts_by_id)
                self.assertEqual(
                    accounts_by_id[account_id]["display_name"],
                    self.env["account.account"].browse(account_id).display_name,
                )

    def test_report_date(self):
        """The preview follows the date of the report."""
        product = self._create_product("Report Dated Product", 10.0)
        self._receive(product, 10.0, self.COST_DATE)
        self._post_entry(
            [(self.stock_valuation_account, 60.0, product)],
            date=self.CLOSING_DATE.date(),
        )
        self._receive(product, 5.0, self.DELIVERY_DATE)

        data = self._report_data(per_product=True, date=self.CLOSING_DATE.date())
        self.assertEqual(
            self._product_lines(data, self.stock_valuation_account),
            [(product.id, 40.0)],
        )
        data = self._report_data(per_product=True)
        self.assertEqual(
            self._product_lines(data, self.stock_valuation_account),
            [(product.id, 90.0)],
        )
