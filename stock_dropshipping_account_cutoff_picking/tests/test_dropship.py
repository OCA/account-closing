# Copyright 2026 Akretion
# @author Guillaume MASSON <guillaume.masson@akretion.com>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from freezegun import freeze_time

from odoo import Command
from odoo.tests import new_test_user, tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged("post_install", "-at_install")
@freeze_time("2026-06-30 12:00:00")
class TestCutoffPickingDropship(AccountTestInvoicingCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.company_data["company"]
        cls.cutoff_account = cls.company_data["default_account_payable"].copy(
            {"code": "CUTOFF1", "account_type": "liability_current", "reconcile": False}
        )
        cls.company.write(
            {
                "default_cutoff_journal_id": cls.company_data[
                    "default_journal_misc"
                ].id,
                "default_accrued_expense_account_id": cls.cutoff_account.id,
                "default_accrued_revenue_account_id": cls.cutoff_account.id,
                "accrual_taxes": False,
            }
        )
        vendor = cls.env["res.partner"].create({"name": "Dropship vendor"})
        product = cls.env["product.product"].create(
            {
                "name": "Dropshipped product",
                "type": "consu",
                "route_ids": [
                    Command.set(
                        [cls.env.ref("stock_dropshipping.route_drop_shipping").id]
                    )
                ],
                "seller_ids": [Command.create({"partner_id": vendor.id, "price": 6})],
                "taxes_id": False,
                "supplier_taxes_id": False,
            }
        )
        cls.sale_order = cls.env["sale.order"].create(
            {
                "partner_id": cls.partner_a.id,
                "order_line": [
                    Command.create(
                        {
                            "product_id": product.id,
                            "product_uom_qty": 5,
                            "price_unit": 10,
                        }
                    )
                ],
            }
        )
        cls.sale_order.action_confirm()
        cls.purchase_order = cls.sale_order._get_purchase_orders()
        cls.purchase_order.button_confirm()
        picking = cls.purchase_order.picking_ids
        picking.move_ids.quantity = 5
        picking.button_validate()
        cls.accountant = new_test_user(
            cls.env,
            login="cutoff_accountant",
            groups="account.group_account_manager,account.group_account_user,"
            "stock.group_stock_user,purchase.group_purchase_user,"
            "sales_team.group_sale_salesman_all_leads",
            company_id=cls.company.id,
            context={"no_reset_password": True},
        )

    def _generate_cutoff(self, cutoff_type):
        cutoff = (
            self.env["account.cutoff"]
            .with_user(self.accountant)
            .create(
                {
                    "cutoff_type": cutoff_type,
                    "company_id": self.company.id,
                    "cutoff_date": "2026-06-30",
                }
            )
        )
        cutoff.get_lines()
        return cutoff

    def test_dropship_received_not_billed_gives_accrued_expense(self):
        cutoff = self._generate_cutoff("accrued_expense")
        self.assertRecordValues(
            cutoff.line_ids, [{"quantity": 5, "price_unit": 6, "amount": -30}]
        )

    def test_dropship_delivered_not_invoiced_gives_accrued_revenue(self):
        cutoff = self._generate_cutoff("accrued_revenue")
        self.assertRecordValues(
            cutoff.line_ids, [{"quantity": 5, "price_unit": 10, "amount": 50}]
        )
