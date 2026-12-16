# Copyright 2026 360ERP (<https://www.360erp.com>)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).

from datetime import date

from freezegun import freeze_time

from odoo.tests import tagged

from .common_accrual import TestAccrualClosingCommon


class TestAccrualPeriodicCommon(TestAccrualClosingCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.stock_accounts = cls.stock_valuation_account | cls.stock_variation_account

    def _create_periodic_product(
        self,
        cost_method="fifo",
        standard_price=9.0,
        expense_account=None,
        is_storable=True,
    ):
        """Periodic product. By default the purchases are booked on the stock
        variation account, like 110200 in the demo and many Dutch setups."""
        category = self.env["product.category"].create(
            {
                "name": f"Periodic {cost_method}",
                "property_valuation": "periodic",
                "property_cost_method": cost_method,
                "property_stock_valuation_account_id": self.stock_valuation_account.id,
                "property_price_difference_account_id": self.price_diff_account.id,
                "property_account_expense_categ_id": (
                    expense_account or self.stock_variation_account
                ).id,
                "property_account_income_categ_id": self.income_account.id,
            }
        )
        return self.env["product.product"].create(
            {
                "name": f"Periodic Product {cost_method}",
                "is_storable": is_storable,
                "categ_id": category.id,
                "standard_price": standard_price,
                "invoice_policy": "order",
            }
        )

    def _receive(self, product, price_unit=10.0):
        order = self._create_purchase_order(product, 10.0, price_unit)
        self._validate_picking(order, 10.0)
        return order

    def _close(self, include_accruals=False):
        """Posted stock closing (and accrual entries) of today."""
        action = self.company.action_close_stock_valuation(
            include_accruals=include_accruals, auto_post=True
        )
        if action.get("res_id"):  # a single move opens in a form
            return self.env["account.move"].browse(action["res_id"])
        return self.env["account.move"].search(action["domain"])

    def _account_balance(self, account, product=None):
        domain = [
            ("account_id", "=", account.id),
            ("parent_state", "=", "posted"),
            ("company_id", "=", self.company.id),
        ]
        if product:
            domain.append(("product_id", "=", product.id))
        lines = self.env["account.move.line"].search(domain)
        return self.company.currency_id.round(sum(lines.mapped("balance")))

    def _assert_no_stock_closing_lines(self, moves):
        self.assertFalse(
            moves.filtered("inventory_closing").line_ids.filtered(
                lambda line: line.account_id in self.stock_accounts
            )
        )


@tagged("post_install", "-at_install")
@freeze_time("2026-01-31 10:00:00")
class TestAccrualPeriodic(TestAccrualPeriodicCommon):
    def test_received_not_billed_fifo_and_average(self):
        """Received not billed: on stock valuation instead of the expense account."""
        for cost_method in ("fifo", "average"):
            with self.subTest(cost_method=cost_method):
                product = self._create_periodic_product(cost_method)
                move = self._create_accrual(self._receive(product), "bill_to_receive")
                self._assert_balances(
                    move.line_ids,
                    [
                        (self.stock_valuation_account, product, 100.0),
                        (self.bills_to_receive_account, False, -100.0),
                    ],
                )
                self._assert_product_on_order_lines(move)

    def test_received_not_billed_other_expense_account(self):
        product = self._create_periodic_product(expense_account=self.expense_account)
        move = self._create_accrual(self._receive(product), "bill_to_receive")
        self._assert_balances(
            move.line_ids,
            [
                (self.stock_valuation_account, product, 100.0),
                (self.bills_to_receive_account, False, -100.0),
            ],
        )

    def test_received_not_billed_analytic_and_accrual_account(self):
        """The analytic distribution and a chosen accrual account are kept."""
        plan = self.env["account.analytic.plan"].create({"name": "Plan"})
        analytic_account = self.env["account.analytic.account"].create(
            {"name": "Project", "plan_id": plan.id}
        )
        product = self._create_periodic_product()
        order = self._create_purchase_order(product, 10.0, 10.0)
        order.order_line.analytic_distribution = {str(analytic_account.id): 100}
        self._validate_picking(order, 10.0)
        accrual_account = self._create_account(
            "Manual Accrual", "XACMAN", "liability_current"
        )
        wizard = (
            self.env["account.accrued.orders.wizard"]
            .with_context(
                active_model=order._name,
                active_ids=order.ids,
                default_accrual_type="bill_to_receive",
            )
            .create({"date": date(2026, 1, 31), "account_id": accrual_account.id})
        )
        moves = self.env["account.move"].search(wizard.create_entries()["domain"])
        move = moves.filtered(lambda m: not m.reversed_entry_id)
        self._assert_balances(
            move.line_ids,
            [
                (self.stock_valuation_account, product, 100.0),
                (accrual_account, False, -100.0),
            ],
        )
        stock_line = move.line_ids.filtered(
            lambda line: line.account_id == self.stock_valuation_account
        )
        self.assertEqual(
            stock_line.analytic_distribution, {str(analytic_account.id): 100}
        )

    def test_received_not_billed_foreign_currency(self):
        currency = self.setup_other_currency("EUR")  # 2 EUR for 1 company currency
        product = self._create_periodic_product()
        order = self._create_purchase_order(product, 10.0, 20.0, currency)
        self._validate_picking(order, 10.0)
        move = self._create_accrual(order, "bill_to_receive")
        self.assertRecordValues(
            move.line_ids.sorted("balance"),
            [
                {
                    "account_id": self.bills_to_receive_account.id,
                    "product_id": False,
                    "balance": -100.0,
                    "amount_currency": -200.0,
                    "currency_id": currency.id,
                },
                {
                    "account_id": self.stock_valuation_account.id,
                    "product_id": product.id,
                    "balance": 100.0,
                    "amount_currency": 200.0,
                    "currency_id": currency.id,
                },
            ],
        )

    def test_billed_not_received_unchanged(self):
        """Billed not received mirrors the bill: on the expense account."""
        for cost_method in ("fifo", "average"):
            with self.subTest(cost_method=cost_method):
                product = self._create_periodic_product(cost_method)
                product.purchase_method = "purchase"
                order = self._create_purchase_order(product, 10.0, 10.0)
                bill = self._create_bill(order)
                self._assert_balances(
                    bill.line_ids.filtered("product_id"),
                    [(self.stock_variation_account, product, 100.0)],
                )
                move = self._create_accrual(order, "billed_not_received")
                self._assert_balances(
                    move.line_ids,
                    [
                        (self.stock_variation_account, product, -100.0),
                        (self.billed_not_received_account, False, 100.0),
                    ],
                )

    def test_standard_unchanged(self):
        """Periodic standard cost keeps the 20.0 accrual: expense account plus
        the price difference against stock variation."""
        product = self._create_periodic_product("standard", 9.0)
        move = self._create_accrual(self._receive(product), "bill_to_receive")
        self._assert_balances(
            move.line_ids,
            [
                (self.stock_variation_account, product, 100.0),
                (self.price_diff_account, product, 10.0),
                (self.stock_variation_account, product, -10.0),
                (self.bills_to_receive_account, False, -100.0),
            ],
        )

    def test_not_storable_unchanged(self):
        product = self._create_periodic_product(is_storable=False)
        move = self._create_accrual(self._receive(product), "bill_to_receive")
        self._assert_balances(
            move.line_ids,
            [
                (self.stock_variation_account, product, 100.0),
                (self.bills_to_receive_account, False, -100.0),
            ],
        )

    def test_sale_unchanged(self):
        """Periodic sale accruals have no cost line: nothing on stock accounts."""
        product = self._create_periodic_product()
        self._receive(product)
        order = self._create_sale_order(product, 2.0, 20.0)
        self._validate_picking(order, 2.0)
        move = self._create_accrual(order, "invoice_to_be_issued")
        self._assert_balances(
            move.line_ids,
            [
                (self.income_account, product, -40.0),
                (self.invoices_to_issue_account, False, 40.0),
            ],
        )


@tagged("post_install", "-at_install")
class TestAccrualPeriodicClosing(TestAccrualPeriodicCommon):
    def test_report_preview_no_variation(self):
        """The Inventory Valuation report shows the accrual and no variation."""
        with freeze_time("2026-01-31 10:00:00"):
            self._receive(self._create_periodic_product())
            data = self.env["account.stock.valuation.report"]._get_report_data()
            self.assertAlmostEqual(data["stock_variation"]["value"], 0.0)
            self.assertAlmostEqual(data["accrual"]["value"], 100.0)

    def test_report_preview_per_product(self):
        """Per product the accrual nets its own product: no product line, no
        line without product (the closing posts nothing for it either)."""
        with freeze_time("2026-01-31 10:00:00"):
            self._receive(self._create_periodic_product())
            data = self.env["account.stock.valuation.report"].get_report_values(
                per_product=True
            )["data"]
            self.assertAlmostEqual(data["stock_variation"]["value"], 0.0)
            self.assertFalse(
                [line for line in data["stock_variation"]["lines"] if line.get("lines")]
            )

    def test_full_flow_fifo(self):
        self._check_full_flow("fifo", self.stock_variation_account)

    def test_full_flow_average(self):
        self._check_full_flow("average", self.stock_variation_account)

    def test_full_flow_other_expense_account(self):
        self._check_full_flow("fifo", self.expense_account)

    def _check_full_flow(self, cost_method, expense_account):
        """Received not billed in January: accrual on stock valuation, no stock
        lines at the closing. Reversal and bill in February: the February closing
        puts stock valuation back on the inventory value."""
        with freeze_time("2026-01-31 10:00:00"):
            product = self._create_periodic_product(
                cost_method, expense_account=expense_account
            )
            order = self._receive(product)
            moves = self._close(include_accruals=True)
            self._assert_no_stock_closing_lines(moves)
            accrual = moves.filtered(
                lambda move: not move.inventory_closing and not move.reversed_entry_id
            )
            self._assert_balances(
                accrual.line_ids,
                [
                    (self.stock_valuation_account, product, 100.0),
                    (self.bills_to_receive_account, False, -100.0),
                ],
            )
            self.assertEqual(self._account_balance(self.stock_valuation_account), 100.0)
            self.assertEqual(self._account_balance(self.stock_variation_account), 0.0)
            reversal = self.env["account.move"].search(
                [("reversed_entry_id", "in", accrual.ids)]
            )
            self.assertEqual(reversal.date, date(2026, 2, 1))

        with freeze_time("2026-02-01 10:00:00"):
            reversal.action_post()
            bill = self._create_bill(order)
            self._assert_balances(
                bill.line_ids.filtered("product_id"),
                [(expense_account, product, 100.0)],
            )
            closing = self._close().filtered("inventory_closing")
            self._assert_balances(
                closing.line_ids,
                [
                    (self.stock_valuation_account, False, 100.0),
                    (self.stock_variation_account, False, -100.0),
                ],
            )
            inventory_value = self.company.get_inventory_value()
            self.assertEqual(inventory_value[self.stock_valuation_account], 100.0)
            self.assertEqual(self._account_balance(self.stock_valuation_account), 100.0)
            self.assertEqual(self._account_balance(self.bills_to_receive_account), 0.0)
            if expense_account == self.stock_variation_account:
                # The bill and the closing cancel out on stock variation.
                self.assertEqual(
                    self._account_balance(self.stock_variation_account), 0.0
                )
            else:
                self.assertEqual(
                    self._account_balance(self.stock_variation_account), -100.0
                )
                self.assertEqual(
                    self._account_balance(self.expense_account, product), 100.0
                )

    def test_billed_not_received_closing_no_stock_lines(self):
        """Billed in January, received in February: no stock lines at the closing."""
        with freeze_time("2026-01-31 10:00:00"):
            product = self._create_periodic_product()
            product.purchase_method = "purchase"
            order = self._create_purchase_order(product, 10.0, 10.0)
            self._create_bill(order)
            moves = self._close(include_accruals=True)
            self._assert_no_stock_closing_lines(moves)
            self.assertEqual(
                self._account_balance(self.stock_variation_account, product), 0.0
            )
            self.assertEqual(
                self._account_balance(self.stock_valuation_account, product), 0.0
            )

    def test_standard_closing_unchanged(self):
        """Periodic standard cost: the closing still posts the stock variation."""
        with freeze_time("2026-01-31 10:00:00"):
            self._receive(self._create_periodic_product("standard", 9.0))
            closing = self._close(include_accruals=True).filtered("inventory_closing")
            self._assert_balances(
                closing.line_ids,
                [
                    (self.stock_valuation_account, False, 90.0),
                    (self.stock_variation_account, False, -90.0),
                ],
            )
