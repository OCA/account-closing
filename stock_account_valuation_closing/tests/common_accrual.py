# Copyright 2026 360ERP (<https://www.360erp.com>)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).

from collections import defaultdict

from odoo import Command, fields

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


class TestAccrualClosingCommon(AccountTestInvoicingCommon):
    """Real-time categories with dedicated accounts, and order/accrual helpers.

    Based on TestAccruedPurchaseOrdersStock (purchase_stock) and
    TestAccruedSaleOrdersStock (sale_stock). Create products inside the frozen
    test date: a standard price set later than the closing date is not in the
    inventory value at that date.
    """

    _test_user_groups = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.tz = "Europe/Amsterdam"
        cls.company.anglo_saxon_accounting = True
        cls.stock_valuation_account = cls._create_account(
            "Accrual Stock Valuation", "XACSV", "asset_current"
        )
        cls.stock_variation_account = cls._create_account(
            "Accrual Stock Variation", "XACVAR"
        )
        cls.stock_valuation_account.account_stock_variation_id = (
            cls.stock_variation_account
        )
        cls.price_diff_account = cls._create_account(
            "Accrual Price Difference", "XACPD"
        )
        cls.bills_to_receive_account = cls.company.account_bills_to_receive_id
        cls.billed_not_received_account = cls.company.account_billed_not_received_id
        cls.invoices_to_issue_account = cls.company.account_invoices_to_issue_id
        cls.invoiced_not_delivered_account = (
            cls.company.account_invoiced_not_delivered_id
        )
        cls.expense_account = cls.company_data["default_account_expense"]
        cls.income_account = cls.company_data["default_account_revenue"]

    @classmethod
    def get_default_groups(cls):
        return super().get_default_groups() | cls.quick_ref(
            "sales_team.group_sale_manager"
        )

    @classmethod
    def _create_account(cls, name, code, account_type="expense"):
        return cls.env["account.account"].create(
            {"name": name, "code": code, "account_type": account_type}
        )

    def _create_real_time_product(self, cost_method="standard", standard_price=9.0):
        category = self.env["product.category"].create(
            {
                "name": f"Real Time {cost_method}",
                "property_valuation": "real_time",
                "property_cost_method": cost_method,
                "property_stock_valuation_account_id": self.stock_valuation_account.id,
                "property_price_difference_account_id": self.price_diff_account.id,
                "property_account_expense_categ_id": self.expense_account.id,
                "property_account_income_categ_id": self.income_account.id,
            }
        )
        return self.env["product.product"].create(
            {
                "name": f"Accrual Product {cost_method}",
                "is_storable": True,
                "categ_id": category.id,
                "standard_price": standard_price,
                "invoice_policy": "order",
            }
        )

    def _create_purchase_order(self, product, qty, price_unit, currency=None):
        vals = {
            "partner_id": self.partner_a.id,
            "order_line": [
                Command.create(
                    {
                        "product_id": product.id,
                        "product_qty": qty,
                        "price_unit": price_unit,
                        "tax_ids": False,
                    }
                )
            ],
        }
        if currency:
            vals["currency_id"] = currency.id
        order = self.env["purchase.order"].create(vals)
        order.button_confirm()
        return order

    def _create_sale_order(self, product, qty, price_unit):
        order = self.env["sale.order"].create(
            {
                "partner_id": self.partner_a.id,
                "order_line": [
                    Command.create(
                        {
                            "product_id": product.id,
                            "product_uom_qty": qty,
                            "price_unit": price_unit,
                            "tax_ids": False,
                        }
                    )
                ],
            }
        )
        order.action_confirm()
        return order

    def _validate_picking(self, order, qty):
        pickings = order.picking_ids.filtered(
            lambda p: p.state not in ("done", "cancel")
        )
        pickings.move_ids.write({"quantity": qty, "picked": True})
        pickings.with_context(skip_backorder=True).button_validate()

    def _create_bill(self, purchase_order, invoice_date=False):
        move = self.env["account.move"].browse(
            purchase_order.action_create_invoice()["res_id"]
        )
        move.invoice_date = invoice_date or fields.Date.today()
        move.action_post()
        return move

    def _create_accrual(self, orders, accrual_type, accrual_date=None):
        wizard = (
            self.env["account.accrued.orders.wizard"]
            .with_context(
                active_model=orders._name,
                active_ids=orders.ids,
                default_accrual_type=accrual_type,
            )
            .create({"date": accrual_date or fields.Date.today()})
        )
        moves = self.env["account.move"].search(wizard.create_entries()["domain"])
        return moves.filtered(lambda m: not m.reversed_entry_id)

    def _get_balances(self, lines):
        """{(account, product): balance} of `lines`, without zero balances."""
        balances = defaultdict(float)
        for line in lines:
            balances[(line.account_id, line.product_id)] += line.balance
        return {
            key: balance
            for key, balance in balances.items()
            if not self.company.currency_id.is_zero(balance)
        }

    def _assert_balances(self, lines, expected):
        """`expected` is a list of (account, product or False, balance)."""
        expected_balances = defaultdict(float)
        for account, product, balance in expected:
            expected_balances[(account, product or self.env["product.product"])] += (
                balance
            )
        self.assertEqual(self._get_balances(lines), dict(expected_balances))

    def _assert_product_on_order_lines(self, move):
        """Only the "Accrued total" lines (on the accrual account) lack a product."""
        accrual_accounts = (
            self.bills_to_receive_account
            | self.billed_not_received_account
            | self.invoices_to_issue_account
            | self.invoiced_not_delivered_account
        )
        for line in move.line_ids:
            if line.account_id in accrual_accounts:
                self.assertFalse(line.product_id, line.name)
            else:
                self.assertTrue(line.product_id, line.name)
