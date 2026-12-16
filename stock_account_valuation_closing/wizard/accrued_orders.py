# Copyright 2026 360ERP (<https://www.360erp.com>)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).

from odoo import Command, models
from odoo.exceptions import UserError

from odoo.addons.account.wizard.accrued_orders import ellipsis

ORDER_LINE_MODELS = ("purchase.order.line", "sale.order.line")
ACCRUAL_ACCOUNT_KEYS = (
    "bills_to_receive",
    "billed_not_received",
    "invoices_to_issue",
    "invoiced_not_delivered",
)
ACCRUAL_TYPE_ACCOUNT_KEYS = {
    "bill_to_receive": "bills_to_receive",
    "billed_not_received": "billed_not_received",
    "invoice_to_be_issued": "invoices_to_issue",
    "invoiced_not_delivered": "invoiced_not_delivered",
}


class AccruedExpenseRevenue(models.TransientModel):
    _inherit = "account.accrued.orders.wizard"

    def _compute_preview_data(self):
        # The preview shows a line without account: the user can still choose
        # an Accrual Account, the entry itself is refused.
        return super(
            AccruedExpenseRevenue,
            self.with_context(accrual_skip_account_check=True),
        )._compute_preview_data()

    def _compute_move_vals(self):
        """Merge the "Accrued total" lines of all orders: one line per account
        and currency (standard merges them per order only), and refuse an entry
        with a line without account.

        Without the check, the stock closing with accruals skips the entry
        silently (res.company._get_accrual_data) while the Inventory Valuation
        report shows it, and the wizard fails on a database constraint.
        """
        move_vals, orders_with_entries, order_lines_with_entries = (
            super()._compute_move_vals()
        )
        product_line_vals, total_vals = [], []
        for command in move_vals["line_ids"]:
            vals = command[2]
            if vals.get("product_id") or vals.get("display_type") == "cogs":
                product_line_vals.append(vals)
            else:
                total_vals.append(vals)
        if len(total_vals) > 1:
            move_vals["line_ids"] = [
                Command.create(vals)
                for vals in product_line_vals + self._merge_aml_vals(total_vals)
            ]
        if not self.env.context.get("accrual_skip_account_check") and any(
            not command[2].get("account_id") for command in move_vals["line_ids"]
        ):
            raise UserError(self._get_missing_account_message(order_lines_with_entries))
        return move_vals, orders_with_entries, order_lines_with_entries

    def _get_missing_account_message(self, order_lines):
        accrual_type = dict(
            self._fields["accrual_type"]._description_selection(self.env)
        ).get(self.accrual_type, "")
        key = ACCRUAL_TYPE_ACCOUNT_KEYS.get(self.accrual_type)
        categories = self.env["product.category"]
        if key:
            for order_line in order_lines:
                accounts = order_line.product_id.with_company(
                    self.company_id
                ).product_tmpl_id.get_product_accounts(
                    fiscal_pos=order_line.order_id.fiscal_position_id
                )
                if not accounts.get(key):
                    categories |= order_line.product_id.categ_id
        if categories:
            return self.env._(
                "No %(accrual_type)s account for the product categories "
                "%(categories)s. Set it on the product category (Account "
                "Properties) or as default in the Accounting settings, or "
                "choose an Accrual Account.",
                accrual_type=accrual_type,
                categories=", ".join(categories.mapped("display_name")),
            )
        return self.env._(
            "The %(accrual_type)s entry has lines without account: check the "
            "income, expense and accrual accounts of the products.",
            accrual_type=accrual_type,
        )

    def _merge_aml_vals(self, vals_list):
        """Merge as standard, but never across products."""
        groups = {}
        for vals in vals_list:
            groups.setdefault(vals.get("product_id"), []).append(vals)
        merged_list = []
        for group in groups.values():
            merged_list += super()._merge_aml_vals(group)
        return merged_list

    def _get_accrual_main_line_vals(self, order_lines, accrual_entry_date):
        if order_lines._name not in ORDER_LINE_MODELS:
            return super()._get_accrual_main_line_vals(order_lines, accrual_entry_date)
        get_vals = super()._get_accrual_main_line_vals

        def get_line_vals(order_line, entry_date):
            if self._is_periodic_stock_accrual(order_line, entry_date):
                # Booked with the inventory lines, see _get_accrual_pending_cogs_vals.
                return [], []
            return get_vals(order_line, entry_date)

        return self._get_accrual_vals_per_line(
            get_line_vals, order_lines, accrual_entry_date
        )

    def _get_accrual_pending_cogs_vals(self, order_lines, accrual_entry_date):
        if order_lines._name not in ORDER_LINE_MODELS:
            vals_list, counterpart_vals_list = super()._get_accrual_pending_cogs_vals(
                order_lines, accrual_entry_date
            )
        else:
            get_vals = super()._get_accrual_pending_cogs_vals
            get_main_vals = super()._get_accrual_main_line_vals

            def get_line_vals(order_line, entry_date):
                if self._is_periodic_stock_accrual(order_line, entry_date):
                    return self._get_periodic_stock_accrual_vals(
                        get_main_vals, order_line, entry_date
                    )
                vals_list, counterpart_vals_list = get_vals(order_line, entry_date)
                if order_line._name == "purchase.order.line":
                    counterpart_vals_list += self._split_purchase_price_difference(
                        order_line, entry_date, vals_list
                    )
                return vals_list, counterpart_vals_list

            vals_list, counterpart_vals_list = self._get_accrual_vals_per_line(
                get_line_vals, order_lines, accrual_entry_date
            )
        # The report preview keeps the products, see res.company._get_accrual_data.
        line_vals_by_type = self.env.context.get("accrual_cogs_vals_by_type")
        if line_vals_by_type is not None:
            line_vals_by_type[self.accrual_type] = vals_list + counterpart_vals_list
        return vals_list, counterpart_vals_list

    def _is_periodic_stock_accrual(self, order_line, accrual_entry_date):
        """Whether a bill to receive of `order_line` is booked on stock valuation
        although the product is valued periodically.

        Goods received and not billed of a periodic FIFO or AVCO product are in the
        inventory value of the closing: on stock valuation the closing posts no
        stock variation for them. Standard-cost products (price difference) and
        billed-not-received quantities (not in stock; the accrual mirrors the bill,
        which books the expense account) keep the standard accrual.
        """
        if order_line._name != "purchase.order.line":
            return False
        product = order_line.product_id.with_company(order_line.order_id.company_id)
        if not (
            product.is_storable
            and product.valuation == "periodic"
            and product.cost_method in ("fifo", "average")
        ):
            return False
        qty_to_bill, __ = self._get_purchase_accrual_qty_and_price_unit(
            order_line, accrual_entry_date
        )
        return qty_to_bill > 0

    def _get_periodic_stock_accrual_vals(
        self, get_main_vals, order_line, accrual_entry_date
    ):
        """The standard accrual of `order_line` with its expense line moved to the
        stock valuation account, returned as inventory lines like a real-time
        product (also in the preview of the Inventory Valuation report)."""
        order = order_line.order_id
        accounts = order_line.product_id.with_company(
            order.company_id
        ).product_tmpl_id.get_product_accounts(fiscal_pos=order.fiscal_position_id)
        vals_list, counterpart_vals_list = get_main_vals(order_line, accrual_entry_date)
        stock_valuation = accounts["stock_valuation"]
        if stock_valuation and accounts["expense"]:
            for vals in vals_list:
                if vals["account_id"] == accounts["expense"].id:
                    vals["account_id"] = stock_valuation.id
        return vals_list, counterpart_vals_list

    def _get_accrual_vals_per_line(self, get_vals, order_lines, accrual_entry_date):
        """Call an accrual hook per order line and set the product on its lines.

        The standard hooks handle each line independently, so this only loses the
        merge of the counterparts, which is redone at the end. "Accrued total"
        lines (on the accrual account) stay without product.
        """
        vals_list, counterpart_vals_list = [], []
        # sudo: the hooks read the cost of the product (sale: the cost of the
        # goods delivered not invoiced, standard cost: the price difference),
        # which a module like product_cost_security restricts to a group. The
        # entry and the Inventory Valuation report need it whoever opens them;
        # without sudo the report fails with an AccessError on standard_price.
        for order_line in order_lines.sudo():
            line_vals_list, line_counterpart_vals_list = get_vals(
                order_line, accrual_entry_date
            )
            product = order_line.product_id
            if product:
                accrual_account_ids = self._get_accrual_order_line_account_ids(
                    order_line
                )
                for vals in line_vals_list:
                    vals["product_id"] = product.id
                for vals in line_counterpart_vals_list:
                    if (
                        vals.get("display_type") == "cogs"
                        or vals["account_id"] not in accrual_account_ids
                    ):
                        vals["product_id"] = product.id
            vals_list += line_vals_list
            counterpart_vals_list += line_counterpart_vals_list
        return vals_list, self._merge_aml_vals(counterpart_vals_list)

    def _get_accrual_order_line_account_ids(self, order_line):
        order = order_line.order_id
        accounts = order_line.product_id.with_company(
            order.company_id
        ).product_tmpl_id.get_product_accounts(fiscal_pos=order.fiscal_position_id)
        account_ids = {
            accounts[key].id for key in ACCRUAL_ACCOUNT_KEYS if accounts.get(key)
        }
        if self.account_id:
            account_ids.add(self.account_id.id)
        return account_ids

    def _split_purchase_price_difference(
        self, order_line, accrual_entry_date, vals_list
    ):
        """Book a standard-cost product on stock valuation at its standard price
        of the accrual date.

        Mirrors the vendor bill (account.move._get_price_difference_lines_vals): the
        stock valuation line of `vals_list` is reduced to quantity x standard price
        and the price difference line returned takes the rest. The accrual
        counterpart keeps the full order amount.
        """
        company = self.company_id
        currency = company.currency_id
        order = order_line.order_id
        product = order_line.product_id.with_company(order.company_id)
        if (
            len(vals_list) != 1
            or not company.anglo_saxon_accounting
            or not (product.is_storable and product.valuation == "real_time")
        ):
            return []
        price_diff_account = order.fiscal_position_id.map_account(
            product._get_price_diff_account()
        )
        if not price_diff_account:
            return []

        stock_vals = vals_list[0]
        qty_to_bill, __ = self._get_purchase_accrual_qty_and_price_unit(
            order_line, accrual_entry_date
        )
        amount = stock_vals["debit"] - stock_vals["credit"]
        standard_price = product.standard_price
        last_value = product._get_last_product_value(
            company._to_datetime_upper_bound(accrual_entry_date)
        ).get(product)
        if last_value:
            # The standard price at the accrual date, like the closing.
            standard_price = last_value.value
        standard_value = (
            product.uom_id._compute_price(standard_price, order_line.uom_id)
            * qty_to_bill
        )
        price_diff = currency.round(amount - standard_value)
        if currency.is_zero(price_diff):
            return []
        stock_balance = amount - price_diff

        stock_amount_currency = price_diff_amount_currency = 0.0
        if "amount_currency" in stock_vals:
            amount_currency = stock_vals["amount_currency"]
            if currency.is_zero(amount):
                stock_amount_currency = currency._convert(
                    stock_balance, order.currency_id, company
                )
            else:
                stock_amount_currency = order.currency_id.round(
                    amount_currency * stock_balance / amount
                )
            price_diff_amount_currency = amount_currency - stock_amount_currency

        new_stock_vals = self._get_aml_vals(
            True, order, stock_balance, stock_amount_currency, stock_vals["account_id"]
        )
        stock_vals.update(
            {
                key: new_stock_vals[key]
                for key in ("debit", "credit", "amount_currency")
                if key in new_stock_vals
            }
        )
        label = self.env._(
            "%(order)s - %(order_line)s; price difference for %(product)s",
            order=order.display_name,
            order_line=ellipsis(order_line.name or product.name, 20),
            product=product.display_name,
        )
        return [
            self._get_aml_vals(
                True,
                order,
                price_diff,
                price_diff_amount_currency,
                price_diff_account.id,
                label=label,
                analytic_distribution=order_line.analytic_distribution or {},
            )
        ]
