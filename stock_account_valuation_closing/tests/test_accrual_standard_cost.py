# Copyright 2026 360ERP (<https://www.360erp.com>)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).

from datetime import date

from freezegun import freeze_time

from odoo import Command
from odoo.tests import tagged

from .common_accrual import TestAccrualClosingCommon


@tagged("post_install", "-at_install")
@freeze_time("2026-01-31 10:00:00")
class TestAccrualStandardCost(TestAccrualClosingCommon):
    def _bill_to_receive(self, product, price_unit=10.0, currency=None):
        order = self._create_purchase_order(product, 10.0, price_unit, currency)
        self._validate_picking(order, 10.0)
        return order, self._create_accrual(order, "bill_to_receive")

    def test_standard_price_below_purchase_price(self):
        product = self._create_real_time_product(standard_price=9.0)
        __, move = self._bill_to_receive(product)
        self._assert_balances(
            move.line_ids,
            [
                (self.stock_valuation_account, product, 90.0),
                (self.price_diff_account, product, 10.0),
                (self.bills_to_receive_account, False, -100.0),
            ],
        )
        self._assert_product_on_order_lines(move)

    def test_standard_price_above_purchase_price(self):
        product = self._create_real_time_product(standard_price=11.0)
        __, move = self._bill_to_receive(product)
        self._assert_balances(
            move.line_ids,
            [
                (self.stock_valuation_account, product, 110.0),
                (self.price_diff_account, product, -10.0),
                (self.bills_to_receive_account, False, -100.0),
            ],
        )

    def test_standard_price_equal_to_purchase_price(self):
        product = self._create_real_time_product(standard_price=10.0)
        __, move = self._bill_to_receive(product)
        self.assertEqual(len(move.line_ids), 2)
        self._assert_balances(
            move.line_ids,
            [
                (self.stock_valuation_account, product, 100.0),
                (self.bills_to_receive_account, False, -100.0),
            ],
        )

    def test_billed_not_received(self):
        product = self._create_real_time_product(standard_price=9.0)
        product.purchase_method = "purchase"
        order = self._create_purchase_order(product, 10.0, 10.0)
        bill = self._create_bill(order)
        self._assert_balances(
            bill.line_ids.filtered(
                lambda line: (
                    line.account_id
                    in self.stock_valuation_account | self.price_diff_account
                )
            ),
            [
                (self.stock_valuation_account, product, 90.0),
                (self.price_diff_account, product, 10.0),
            ],
        )
        move = self._create_accrual(order, "billed_not_received")
        self._assert_balances(
            move.line_ids,
            [
                (self.stock_valuation_account, product, -90.0),
                (self.price_diff_account, product, -10.0),
                (self.billed_not_received_account, False, 100.0),
            ],
        )
        self._assert_product_on_order_lines(move)

    def test_billed_not_received_standard_above_purchase_price(self):
        product = self._create_real_time_product(standard_price=11.0)
        product.purchase_method = "purchase"
        order = self._create_purchase_order(product, 10.0, 10.0)
        self._create_bill(order)
        move = self._create_accrual(order, "billed_not_received")
        self._assert_balances(
            move.line_ids,
            [
                (self.stock_valuation_account, product, -110.0),
                (self.price_diff_account, product, 10.0),
                (self.billed_not_received_account, False, 100.0),
            ],
        )

    def test_billed_not_received_fifo(self):
        product = self._create_real_time_product("fifo", 9.0)
        product.purchase_method = "purchase"
        order = self._create_purchase_order(product, 10.0, 10.0)
        self._create_bill(order)
        move = self._create_accrual(order, "billed_not_received")
        self._assert_balances(
            move.line_ids,
            [
                (self.stock_valuation_account, product, -100.0),
                (self.billed_not_received_account, False, 100.0),
            ],
        )

    def test_fifo_and_average_unchanged(self):
        for cost_method in ("fifo", "average"):
            with self.subTest(cost_method=cost_method):
                product = self._create_real_time_product(cost_method, 9.0)
                __, move = self._bill_to_receive(product)
                self._assert_balances(
                    move.line_ids,
                    [
                        (self.stock_valuation_account, product, 100.0),
                        (self.bills_to_receive_account, False, -100.0),
                    ],
                )
                self._assert_product_on_order_lines(move)

    def test_continental_no_price_difference(self):
        self.company.anglo_saxon_accounting = False
        product = self._create_real_time_product(standard_price=9.0)
        __, move = self._bill_to_receive(product)
        self._assert_balances(
            move.line_ids,
            [
                (self.stock_valuation_account, product, 100.0),
                (self.bills_to_receive_account, False, -100.0),
            ],
        )

    def test_foreign_currency(self):
        currency = self.setup_other_currency("EUR")  # 2 EUR for 1 company currency
        product = self._create_real_time_product(standard_price=9.0)
        __, move = self._bill_to_receive(product, price_unit=20.0, currency=currency)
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
                    "account_id": self.price_diff_account.id,
                    "product_id": product.id,
                    "balance": 10.0,
                    "amount_currency": 20.0,
                    "currency_id": currency.id,
                },
                {
                    "account_id": self.stock_valuation_account.id,
                    "product_id": product.id,
                    "balance": 90.0,
                    "amount_currency": 180.0,
                    "currency_id": currency.id,
                },
            ],
        )

    def test_merge_per_product(self):
        """Two products in one order: the "Accrued total" lines merge, the rest not."""
        product_1 = self._create_real_time_product(standard_price=9.0)
        product_2 = self._create_real_time_product(standard_price=8.0)
        order = self._create_purchase_order(product_1, 10.0, 10.0)
        order.order_line = [
            Command.create(
                {
                    "product_id": product_2.id,
                    "product_qty": 10.0,
                    "price_unit": 10.0,
                    "tax_ids": False,
                }
            )
        ]
        self._validate_picking(order, 10.0)
        move = self._create_accrual(order, "bill_to_receive")
        self.assertEqual(len(move.line_ids), 5)
        self._assert_balances(
            move.line_ids,
            [
                (self.stock_valuation_account, product_1, 90.0),
                (self.price_diff_account, product_1, 10.0),
                (self.stock_valuation_account, product_2, 80.0),
                (self.price_diff_account, product_2, 20.0),
                (self.bills_to_receive_account, False, -200.0),
            ],
        )

    def test_merge_order_lines_of_the_same_product(self):
        """Order lines P1, P2, P1: the lines of P1 merge, not those of P2.

        Standard merges the cost lines of all products into one line (see
        sale_stock
        test_accrued_order_in_anglo_saxon_standard_perpetual_multiple_so_lines):
        with a product on each line they merge per product.
        """
        product_1 = self._create_real_time_product(standard_price=9.0)
        product_2 = self._create_real_time_product(standard_price=8.0)
        order = self._create_sale_order(product_1, 10.0, 20.0)
        order.order_line = [
            Command.create(
                {
                    "product_id": product.id,
                    "product_uom_qty": 10.0,
                    "price_unit": 20.0,
                    "tax_ids": False,
                }
            )
            for product in (product_2, product_1)
        ]
        self._validate_picking(order, 10.0)
        move = self._create_accrual(order, "invoice_to_be_issued")
        cost_lines = move.line_ids.filtered(
            lambda line: line.account_id == self.expense_account
        )
        self.assertEqual(len(cost_lines), 2)
        self._assert_balances(
            cost_lines,
            [
                (self.expense_account, product_1, 180.0),
                (self.expense_account, product_2, 80.0),
            ],
        )
        self._assert_product_on_order_lines(move)

    def test_sale_delivered_not_invoiced(self):
        product = self._create_real_time_product(standard_price=9.0)
        order = self._create_sale_order(product, 2.0, 20.0)
        self._validate_picking(order, 2.0)
        move = self._create_accrual(order, "invoice_to_be_issued")
        self._assert_balances(
            move.line_ids,
            [
                (self.income_account, product, -40.0),
                (self.invoices_to_issue_account, False, 40.0),
                (self.stock_valuation_account, product, -18.0),
                (self.expense_account, product, 18.0),
            ],
        )
        self._assert_product_on_order_lines(move)

    def test_sale_invoiced_not_delivered(self):
        product = self._create_real_time_product(standard_price=9.0)
        order = self._create_sale_order(product, 2.0, 20.0)
        order._create_invoices().action_post()
        move = self._create_accrual(order, "invoiced_not_delivered")
        self._assert_balances(
            move.line_ids,
            [
                (self.income_account, product, 40.0),
                (self.invoiced_not_delivered_account, False, -40.0),
                (self.stock_valuation_account, product, 18.0),
                (self.expense_account, product, -18.0),
            ],
        )
        self._assert_product_on_order_lines(move)


@tagged("post_install", "-at_install")
class TestAccrualStandardCostClosing(TestAccrualClosingCommon):
    def test_closing_with_accruals_and_bill(self):
        """Month-end closing with accruals, then reversal and bill in the next month."""
        stock_accounts = self.stock_valuation_account | self.stock_variation_account
        with freeze_time("2026-01-31 10:00:00"):
            product = self._create_real_time_product(standard_price=9.0)
            order = self._create_purchase_order(product, 10.0, 10.0)
            self._validate_picking(order, 10.0)
            action = self.company.action_close_stock_valuation(
                include_accruals=True, auto_post=True
            )
            moves = self.env["account.move"].search(action["domain"])
            closing = moves.filtered("inventory_closing")
            self.assertFalse(
                closing.line_ids.filtered(
                    lambda line: line.account_id in stock_accounts
                )
            )
            accrual = moves.filtered(
                lambda move: not move.inventory_closing and not move.reversed_entry_id
            )
            self._assert_balances(
                accrual.line_ids,
                [
                    (self.stock_valuation_account, product, 90.0),
                    (self.price_diff_account, product, 10.0),
                    (self.bills_to_receive_account, False, -100.0),
                ],
            )
            self._assert_product_on_order_lines(accrual)
            reversal = self.env["account.move"].search(
                [("reversed_entry_id", "in", accrual.ids)]
            )
            self.assertEqual(reversal.date, date(2026, 2, 1))

        with freeze_time("2026-02-01 10:00:00"):
            reversal.action_post()
            self._create_bill(order)
            product_lines = self.env["account.move.line"].search(
                [("product_id", "=", product.id), ("parent_state", "=", "posted")]
            )
            self.assertFalse(
                product_lines.filtered(
                    lambda line: line.account_id == self.stock_variation_account
                )
            )
            stock_lines = product_lines.filtered(
                lambda line: line.account_id == self.stock_valuation_account
            )
            self.assertAlmostEqual(sum(stock_lines.mapped("balance")), 90.0)
            price_diff_lines = product_lines.filtered(
                lambda line: line.account_id == self.price_diff_account
            )
            self.assertAlmostEqual(sum(price_diff_lines.mapped("balance")), 10.0)
            self.assertAlmostEqual(
                sum(
                    price_diff_lines.filtered(
                        lambda line: line.date <= date(2026, 1, 31)
                    ).mapped("balance")
                ),
                10.0,
            )
            closing_vals = self.company.with_context(
                allowed_company_ids=self.company.ids
            )._action_close_stock_valuation(at_date=date(2026, 2, 1))
            self.assertFalse(
                [
                    vals
                    for vals in closing_vals
                    if vals["account_id"] in stock_accounts.ids
                ]
            )

    def _close_billed_not_received(self, per_product, cancelled_receipt=False):
        """Request 1861 finding 2: standard 9, PO 10 x 10, billed 10, received 0.

        Bill: stock 100 - 10 (price difference 10); accrual: stock -90, price
        difference -10. The product has no stock and a stock balance of 0, so
        the closing has nothing to post for it.

        `cancelled_receipt`: the staging case. An earlier order of the product
        was received (10 in stock) and then cancelled: a cancelled order gets no
        bill-to-receive accrual, so the closing books the 10 x 9 in stock.
        """
        self.company.stock_closing_per_product = per_product
        stock_accounts = self.stock_valuation_account | self.stock_variation_account
        with freeze_time("2026-01-31 10:00:00"):
            product = self._create_real_time_product(standard_price=9.0)
            product.purchase_method = "purchase"
            if cancelled_receipt:
                received_order = self._create_purchase_order(product, 10.0, 10.0)
                self._validate_picking(received_order, 10.0)
                received_order.button_cancel()
                self.assertEqual(received_order.state, "cancel")
                self.assertEqual(product.qty_available, 10.0)
            order = self._create_purchase_order(product, 10.0, 10.0)
            self._create_bill(order)
            action = self.company.action_close_stock_valuation(
                include_accruals=True, auto_post=True
            )
        moves = self.env["account.move"].search(action["domain"])
        accrual = moves.filtered(
            lambda move: not move.inventory_closing and not move.reversed_entry_id
        )
        self._assert_balances(
            accrual.line_ids,
            [
                (self.stock_valuation_account, product, -90.0),
                (self.price_diff_account, product, -10.0),
                (self.billed_not_received_account, False, 100.0),
            ],
        )
        stock_lines = self.env["account.move.line"].search(
            [
                ("account_id", "=", self.stock_valuation_account.id),
                ("product_id", "=", product.id),
                ("parent_state", "=", "posted"),
                ("move_id.inventory_closing", "=", False),
            ]
        )
        self.assertAlmostEqual(sum(stock_lines.mapped("balance")), 0.0)
        closing = moves.filtered("inventory_closing")
        closing_lines = closing.line_ids.filtered(
            lambda line: line.account_id in stock_accounts
        )
        if not cancelled_receipt:
            self.assertFalse(
                closing_lines, "Nothing to close: no stock and a stock balance of 0."
            )
            return
        # Same amounts with and without the setting: the split only adds the product.
        self._assert_balances(
            closing_lines,
            [
                (self.stock_valuation_account, product if per_product else False, 90),
                (
                    self.stock_variation_account,
                    product if per_product else False,
                    -90,
                ),
            ],
        )

    def test_closing_billed_not_received(self):
        self._close_billed_not_received(per_product=False)

    def test_closing_per_product_billed_not_received(self):
        self._close_billed_not_received(per_product=True)

    def test_closing_billed_not_received_cancelled_receipt(self):
        self._close_billed_not_received(per_product=False, cancelled_receipt=True)

    def test_closing_per_product_billed_not_received_cancelled_receipt(self):
        self._close_billed_not_received(per_product=True, cancelled_receipt=True)

    def test_past_accrual_uses_the_standard_price_of_its_date(self):
        """Accrual of January 31st made on February 5th, after a cost update:
        stock valuation at the standard price of January 31st."""
        with freeze_time("2026-01-30 10:00:00"):
            product = self._create_real_time_product(standard_price=9.0)
            order = self._create_purchase_order(product, 10.0, 10.0)
            self._validate_picking(order, 10.0)
        with freeze_time("2026-02-05 10:00:00"):
            product.standard_price = 11.0
            move = self._create_accrual(
                order, "bill_to_receive", accrual_date=date(2026, 1, 31)
            )
        self._assert_balances(
            move.line_ids,
            [
                (self.stock_valuation_account, product, 90.0),
                (self.price_diff_account, product, 10.0),
                (self.bills_to_receive_account, False, -100.0),
            ],
        )
