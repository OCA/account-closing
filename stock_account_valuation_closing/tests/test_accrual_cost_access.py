# Copyright 2026 360ERP (<https://www.360erp.com>)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).

from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests import new_test_user, tagged

from .common_accrual import TestAccrualClosingCommon


@tagged("post_install", "-at_install")
@freeze_time("2026-01-31 10:00:00")
class TestAccrualCostAccess(TestAccrualClosingCommon):
    """The Inventory Valuation report and the accruals for a user who may not
    read product costs (request 1861).

    With product_cost_security (Colmore), standard_price is restricted to a
    group. The accrual hooks read it: the cost of the goods delivered not
    invoiced (sale) and the standard price of the price difference (purchase).
    Once the accrual accounts were set, the report raised an AccessError for
    users outside that group and could not be opened.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(
            cls.env,
            login="accrual_no_cost",
            groups="base.group_user,account.group_account_user,"
            "account.group_account_manager,"
            "stock.group_stock_manager,purchase.group_purchase_manager,"
            "sales_team.group_sale_manager",
        )

    def setUp(self):
        super().setUp()
        # What product_cost_security does: no access to standard_price outside
        # its group (here: for the test user).
        user_id = self.user.id
        for model in ("product.product", "product.template"):
            model_class = type(self.env[model])
            has_field_access = model_class._has_field_access

            def _has_field_access(record, field, operation, _orig=has_field_access):
                if (
                    field.name == "standard_price"
                    and not record.env.su
                    and record.env.uid == user_id
                ):
                    return False
                return _orig(record, field, operation)

            self.patch(model_class, "_has_field_access", _has_field_access)

    def _create_open_orders(self):
        """A real-time standard-cost product: delivered not invoiced, and
        received not billed above its standard price."""
        product = self._create_real_time_product(standard_price=9.0)
        purchase = self._create_purchase_order(product, 10.0, 10.0)
        self._validate_picking(purchase, 10.0)
        sale = self._create_sale_order(product, 2.0, 20.0)
        self._validate_picking(sale, 2.0)
        return product, purchase, sale

    def test_restricted_cost_simulated(self):
        """The patch denies standard_price, as product_cost_security does."""
        product = self._create_real_time_product()
        with self.assertRaises(AccessError):
            product.with_user(self.user).standard_price  # noqa: B018

    def test_report_without_cost_access(self):
        _product, _purchase, _sale = self._create_open_orders()
        report = self.env["account.stock.valuation.report"].with_user(self.user)
        for per_product in (False, True):
            data = report.get_report_values(per_product=per_product)["data"]
            types = {line.get("accrual_type") for line in data["accrual"]["lines"]}
            self.assertIn("bill_to_receive", types)
            self.assertIn("invoice_to_be_issued", types)
        # Same accruals as for the superuser.
        data_su = (
            self.env["account.stock.valuation.report"]
            .sudo()
            .get_report_values(per_product=True)["data"]
        )
        self.assertEqual(data["accrual"], data_su["accrual"])

    def _create_accrual_as_user(self, orders, accrual_type):
        wizard = (
            self.env["account.accrued.orders.wizard"]
            .with_user(self.user)
            .with_context(
                active_model=orders._name,
                active_ids=orders.ids,
                default_accrual_type=accrual_type,
            )
            .create({"date": fields.Date.today()})
        )
        moves = self.env["account.move"].search(wizard.create_entries()["domain"])
        return moves.filtered(lambda m: not m.reversed_entry_id)

    def test_accrual_entries_without_cost_access(self):
        """The accrual entries themselves, by the same user: price difference at
        the standard price, cost of the goods delivered at the standard price."""
        product, purchase, sale = self._create_open_orders()
        self._assert_balances(
            self._create_accrual_as_user(purchase, "bill_to_receive").line_ids,
            [
                (self.stock_valuation_account, product, 90.0),
                (self.price_diff_account, product, 10.0),
                (self.bills_to_receive_account, False, -100.0),
            ],
        )
        self._assert_balances(
            self._create_accrual_as_user(sale, "invoice_to_be_issued").line_ids,
            [
                (self.income_account, product, -40.0),
                (self.invoices_to_issue_account, False, 40.0),
                (self.stock_valuation_account, product, -18.0),
                (self.expense_account, product, 18.0),
            ],
        )
