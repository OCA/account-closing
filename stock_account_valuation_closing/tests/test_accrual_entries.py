# Copyright 2026 360ERP (<https://www.360erp.com>)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).

from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common_accrual import TestAccrualClosingCommon


@tagged("post_install", "-at_install")
@freeze_time("2026-01-31 10:00:00")
class TestAccrualEntries(TestAccrualClosingCommon):
    """One "Accrued total" line per account, and no silent skip of an accrual
    without account (request 1861)."""

    def _received_purchase_order(self, product, currency=None):
        order = self._create_purchase_order(product, 10.0, 10.0, currency)
        self._validate_picking(order, 10.0)
        return order

    def _accrued_total_lines(self, move):
        return move.line_ids.filtered(lambda line: line.name == "Accrued total")

    def test_accrued_total_merged_across_orders(self):
        """Three orders: one "Accrued total" line, the product lines stay."""
        products = [
            self._create_real_time_product(standard_price=price)
            for price in (9.0, 10.0, 11.0)
        ]
        orders = self.env["purchase.order"].concat(
            self._received_purchase_order(product) for product in products
        )
        move = self._create_accrual(orders, "bill_to_receive")
        self.assertRecordValues(
            self._accrued_total_lines(move),
            [
                {
                    "account_id": self.bills_to_receive_account.id,
                    "product_id": False,
                    "balance": -300.0,
                }
            ],
        )
        self._assert_balances(
            move.line_ids,
            [
                (self.stock_valuation_account, products[0], 90.0),
                (self.price_diff_account, products[0], 10.0),
                (self.stock_valuation_account, products[1], 100.0),
                (self.stock_valuation_account, products[2], 110.0),
                (self.price_diff_account, products[2], -10.0),
                (self.bills_to_receive_account, False, -300.0),
            ],
        )
        self._assert_product_on_order_lines(move)

    def test_accrued_total_merged_across_sale_orders(self):
        product = self._create_real_time_product(standard_price=9.0)
        orders = self.env["sale.order"]
        for __ in range(2):
            order = self._create_sale_order(product, 2.0, 20.0)
            self._validate_picking(order, 2.0)
            orders |= order
        move = self._create_accrual(orders, "invoice_to_be_issued")
        self.assertRecordValues(
            self._accrued_total_lines(move),
            [{"account_id": self.invoices_to_issue_account.id, "balance": 80.0}],
        )
        self.assertEqual(
            len(
                move.line_ids.filtered(
                    lambda line: line.account_id == self.income_account
                )
            ),
            2,
        )

    def test_accrued_total_analytic_distribution(self):
        plan = self.env["account.analytic.plan"].create({"name": "Accrual Plan"})
        analytic_1, analytic_2 = self.env["account.analytic.account"].create(
            [
                {"name": "Accrual Analytic 1", "plan_id": plan.id},
                {"name": "Accrual Analytic 2", "plan_id": plan.id},
            ]
        )
        product = self._create_real_time_product(standard_price=10.0)
        orders = self.env["purchase.order"]
        for analytic in (analytic_1, analytic_2):
            order = self._received_purchase_order(product)
            order.order_line.analytic_distribution = {str(analytic.id): 100.0}
            orders |= order
        move = self._create_accrual(orders, "bill_to_receive")
        accrued_total = self._accrued_total_lines(move)
        self.assertEqual(len(accrued_total), 1)
        self.assertEqual(accrued_total.balance, -200.0)
        self.assertEqual(
            accrued_total.analytic_distribution,
            {str(analytic_1.id): 50.0, str(analytic_2.id): 50.0},
        )

    def test_accrued_total_per_currency_in_closing(self):
        """The closing accrues orders of several currencies in one entry: one
        "Accrued total" line per currency."""
        currency = self.setup_other_currency("EUR")
        product = self._create_real_time_product(standard_price=10.0)
        self._received_purchase_order(product)
        self._received_purchase_order(product)
        self._received_purchase_order(product, currency)
        action = self.company.action_close_stock_valuation(
            include_accruals=True, auto_post=True
        )
        moves = self.env["account.move"].search(action["domain"])
        accrual = moves.filtered(
            lambda move: not move.inventory_closing and not move.reversed_entry_id
        )
        self.assertRecordValues(
            self._accrued_total_lines(accrual).sorted("balance"),
            [
                {
                    "account_id": self.bills_to_receive_account.id,
                    "currency_id": self.company.currency_id.id,
                    "balance": -200.0,
                },
                {
                    "account_id": self.bills_to_receive_account.id,
                    "currency_id": currency.id,
                    "balance": -50.0,
                },
            ],
        )

    def _clear_sale_accrual_accounts(self):
        self.company.write(
            {
                "account_invoices_to_issue_id": False,
                "account_invoiced_not_delivered_id": False,
            }
        )

    def test_closing_without_sale_accrual_account(self):
        """Colmore company 215: no Invoices to be Issued account on the category
        nor the company. Standard skips the accrual entry silently while the
        Inventory Valuation report shows it; the closing tells what to set."""
        self._clear_sale_accrual_accounts()
        product = self._create_real_time_product(standard_price=9.0)
        order = self._create_sale_order(product, 2.0, 20.0)
        self._validate_picking(order, 2.0)
        with self.assertRaisesRegex(UserError, product.categ_id.display_name):
            self.company.action_close_stock_valuation(
                include_accruals=True, auto_post=True
            )

    def test_wizard_without_sale_accrual_account(self):
        """The wizard opens (its Accrual Account can fill the gap) and refuses
        to create the entry without account."""
        self._clear_sale_accrual_accounts()
        product = self._create_real_time_product(standard_price=9.0)
        order = self._create_sale_order(product, 2.0, 20.0)
        order._create_invoices().action_post()
        wizard = (
            self.env["account.accrued.orders.wizard"]
            .with_context(
                active_model=order._name,
                active_ids=order.ids,
                default_accrual_type="invoiced_not_delivered",
            )
            .create({"date": fields.Date.today()})
        )
        self.assertTrue(wizard.preview_data)
        with self.assertRaisesRegex(UserError, "Invoiced not delivered"):
            wizard.create_entries()
        wizard.account_id = self.company_data["default_account_assets"]
        moves = self.env["account.move"].search(wizard.create_entries()["domain"])
        self.assertEqual(len(moves), 2)
