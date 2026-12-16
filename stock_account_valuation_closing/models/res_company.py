# Copyright 2025-2026 360ERP (<https://www.360erp.com>)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).

from collections import defaultdict

from odoo import fields, models
from odoo.fields import Domain


class ResCompany(models.Model):
    _inherit = "res.company"

    stock_closing_per_product = fields.Boolean(
        string="Stock Closing per Product",
        help="Split the lines of the stock closing entry per product, so the "
        "balance of the stock accounts can be analysed per product.",
    )

    # -------------------------------------------------------------------------
    # Closing entry
    # -------------------------------------------------------------------------

    def _split_closing_per_product(self):
        """Whether the closing lines are split per product.

        The Inventory Valuation report (``inventory_data`` in the context) folds
        the lines per account: it only splits them to show the stock variation
        per product (``stock_variation_per_product``), whatever the setting.
        """
        if "inventory_data" in self.env.context:
            return bool(self.env.context.get("stock_variation_per_product"))
        return self.stock_closing_per_product

    def _get_closing_move_extra_aml_vals(self, at_date):
        # _get_location_valuation_vals() is also called outside the closing
        # (stock report, mrp_account): only the closing asks for the split.
        company = self
        if self._split_closing_per_product():
            company = self.with_context(location_valuation_per_product=True)
        return super(ResCompany, company)._get_closing_move_extra_aml_vals(at_date)

    def _get_stock_valuation_account_vals(self, at_date=None, extra_aml_vals_list=None):
        vals_list = super()._get_stock_valuation_account_vals(
            at_date, extra_aml_vals_list
        )
        if self._split_closing_per_product():
            vals_list = self._split_stock_valuation_account_vals(
                vals_list, at_date, extra_aml_vals_list
            )
        return vals_list

    def _get_continental_realtime_variation_vals(
        self, at_date=None, extra_aml_vals_list=None
    ):
        vals_list = super()._get_continental_realtime_variation_vals(
            at_date, extra_aml_vals_list
        )
        if vals_list and self._split_closing_per_product():
            vals_list = self._split_continental_variation_vals(
                vals_list, at_date, extra_aml_vals_list
            )
        return vals_list

    def _get_accrual_candidate_lines(self, date=False):
        """Keep the purchases of periodic FIFO and AVCO products in the accruals
        of the stock closing and the Inventory Valuation report.

        Standard only accrues real-time products there (Odoo 20.0 4f202c119).
        A bill to receive of these products is booked on stock valuation (see
        wizard/accrued_orders.py), so the closing posts no stock variation for
        the goods received not billed, and a bill booked before the receipt is
        taken back from stock variation by the billed-not-received accrual.
        """
        candidates = super()._get_accrual_candidate_lines(date=date)
        order_lines = (
            self.env["purchase.order.line"]
            ._get_accrual_line_ids(
                date=date,
                extra_domain=Domain(
                    [
                        ("company_id", "=", self.id),
                        ("product_id.is_storable", "=", True),
                        ("product_id.valuation", "=", "periodic"),
                    ]
                ),
            )
            .filtered(
                lambda line: (
                    line.product_id.with_company(self).cost_method
                    in ("fifo", "average")
                )
            )
        )
        for accrual_type, sign in (("bill_to_receive", 1), ("billed_not_received", -1)):
            candidates[accrual_type] = candidates.get(
                accrual_type, self.env["purchase.order.line"]
            ) | order_lines.filtered(
                lambda line, sign=sign: sign * line.amount_to_invoice_at_date > 0
            )
        return candidates

    def _get_accrual_data(self, date=False, post=True):
        """Keep the product on the pending accrual lines of the report preview.

        The Inventory Valuation report subtracts them from the stock variation
        as if they were posted; posted, they carry their product (see
        wizard/accrued_orders.py), so the stock variation per product needs it.
        """
        if not self.env.context.get("stock_variation_per_product"):
            return super()._get_accrual_data(date=date, post=post)
        line_vals_by_type = {}
        company = self.with_context(accrual_cogs_vals_by_type=line_vals_by_type)
        accrual_data = super(ResCompany, company)._get_accrual_data(
            date=date, post=post
        )
        for accrual_type, entry in accrual_data.items():
            line_vals_list = line_vals_by_type.get(accrual_type, [])
            # Same lists in the same order: the balance vals are built from them.
            if len(line_vals_list) != len(entry["cogs_vals"]):
                continue
            for vals, line_vals in zip(entry["cogs_vals"], line_vals_list, strict=True):
                vals["product_id"] = line_vals.get("product_id") or False
        return accrual_data

    # -------------------------------------------------------------------------
    # Per product split
    # -------------------------------------------------------------------------

    def _prepare_inventory_product_aml_vals(
        self, debit_acc, credit_acc, balance, ref, product
    ):
        vals_list = self._prepare_inventory_aml_vals(
            debit_acc, credit_acc, balance, ref
        )
        for vals in vals_list:
            vals["product_id"] = product.id
        return vals_list

    def _split_inventory_aml_vals_per_product(
        self, debit_acc, credit_acc, total, amount_by_product, ref
    ):
        """Pairs per product plus one pair without product for the rest.

        The lines sum to ``total``, so the totals per account stay the standard ones.
        """
        currency = self.currency_id
        vals_list = []
        remaining = total
        for product, amount in amount_by_product.items():
            amount = currency.round(amount)
            if not product or currency.is_zero(amount):
                continue
            vals_list += self._prepare_inventory_product_aml_vals(
                debit_acc, credit_acc, amount, ref, product
            )
            remaining -= amount
        if not currency.is_zero(remaining):
            vals_list += self._prepare_inventory_aml_vals(
                debit_acc, credit_acc, currency.round(remaining), ref
            )
        return vals_list

    def _get_extra_balance_per_product(self, vals_list=None):
        """Per product version of _get_extra_balance()."""
        extra_balance = defaultdict(float)
        for vals in vals_list or []:
            key = (vals["account_id"], vals.get("product_id") or False)
            extra_balance[key] += vals["balance"]
        return extra_balance

    def _get_inventory_accounting_value_per_product(self, accounts, at_date=None):
        """Same as get_inventory_accounting_value(), per (account, product)."""
        self.ensure_one()
        domain = Domain(
            [
                ("account_id", "in", accounts.ids),
                ("company_id", "=", self.id),
                ("parent_state", "=", "posted"),
            ]
        )
        if at_date:
            domain &= Domain([("date", "<=", at_date)])
        return {
            (account, product): balance
            for account, product, balance in self.env["account.move.line"]._read_group(
                domain, ["account_id", "product_id"], ["balance:sum"]
            )
        }

    def _split_stock_valuation_account_vals(
        self, vals_list, at_date=None, extra_aml_vals_list=None
    ):
        """Replace the stock variation lines by lines per product.

        After the closing, the balance of a product on its valuation account is
        its inventory value. Journal items without product (older closings,
        manual entries) are corrected on a line without product.
        """
        self.ensure_one()
        accounts_by_product = self.with_context(
            prefetch_fields=False
        )._get_accounts_by_product(at_date)
        value_by_account_product = {}
        for product, accounts in accounts_by_product.items():
            if accounts["valuation"]:
                value_by_account_product[accounts["valuation"], product] = (
                    product.with_context(to_date=at_date).total_value
                )
        # Same valuation accounts as standard (get_inventory_accounting_value).
        valuation_accounts = self.env["account.account"].union(
            account for account, __ in value_by_account_product
        )
        accounting = self._get_inventory_accounting_value_per_product(
            valuation_accounts, at_date
        )
        extra = self._get_extra_balance_per_product(extra_aml_vals_list)

        # Total of the standard line of each valuation account.
        total_by_account = defaultdict(float)
        for vals in vals_list:
            if vals["account_id"] in valuation_accounts.ids:
                total_by_account[vals["account_id"]] += vals["balance"]

        amount_by_account = defaultdict(lambda: defaultdict(float))
        for (account, product), value in value_by_account_product.items():
            amount_by_account[account][product] += value
        for (account, product), balance in accounting.items():
            amount_by_account[account][product] -= balance
        for (account_id, product_id), balance in extra.items():
            account = self.env["account.account"].browse(account_id)
            if account in amount_by_account:
                product = self.env["product.product"].browse(product_id)
                amount_by_account[account][product] -= balance

        label = self.env._(
            "Closing: Stock Variation Global for company [%(company)s]",
            company=self.display_name,
        )
        new_vals_list = []
        for account, amount_by_product in amount_by_account.items():
            account_variation = (
                account.account_stock_variation_id or self.expense_account_id
            )
            if not account_variation:
                continue
            new_vals_list += self._split_inventory_aml_vals_per_product(
                account,
                account_variation,
                total_by_account.get(account.id, 0.0),
                amount_by_product,
                label,
            )
        return new_vals_list

    def _split_continental_variation_vals(
        self, vals_list, at_date=None, extra_aml_vals_list=None
    ):
        """Split the variation over the period per product, as in standard:

        balance(A, p) today - extra(A, p) - balance(A, p) at the start of the
        fiscal year + balance(V, p) at the closing date, for each valuation
        account A sharing the variation account V and expense account E.
        """
        self.ensure_one()
        Account = self.env["account.account"]
        accounts = Account.union(
            accounts["valuation"]
            for accounts in self._get_accounts_by_product().values()
            if accounts["valuation"]
        ).filtered(
            lambda a: a.account_stock_variation_id and a.account_stock_expense_id
        )
        total_by_accounts = {
            (
                account.account_stock_variation_id.id,
                account.account_stock_expense_id.id,
            ): 0.0
            for account in accounts
        }
        # vals_list holds the standard pairs: (variation, expense). Lines of
        # another shape (added by another module) are left as they are.
        if len(vals_list) % 2:
            return vals_list
        for variation_vals, expense_vals in zip(
            vals_list[0::2], vals_list[1::2], strict=True
        ):
            key = (variation_vals["account_id"], expense_vals["account_id"])
            if key not in total_by_accounts:
                return vals_list
            total_by_accounts[key] += expense_vals["balance"]

        fiscal_year_date_from = self.compute_fiscalyear_dates(
            self._get_company_today()
        )["date_from"]
        accounting_today = self._get_inventory_accounting_value_per_product(accounts)
        accounting_fy_start = self._get_inventory_accounting_value_per_product(
            accounts, fiscal_year_date_from
        )
        extra = self._get_extra_balance_per_product(extra_aml_vals_list)
        variation_ids = {variation_id for variation_id, __ in total_by_accounts}
        existing = self._get_inventory_accounting_value_per_product(
            Account.browse(variation_ids), at_date
        )

        amount_by_accounts = defaultdict(lambda: defaultdict(float))
        for (account, product), balance in accounting_today.items():
            key = (
                account.account_stock_variation_id.id,
                account.account_stock_expense_id.id,
            )
            if key in total_by_accounts:
                amount_by_accounts[key][product] += balance
        for (account, product), balance in accounting_fy_start.items():
            key = (
                account.account_stock_variation_id.id,
                account.account_stock_expense_id.id,
            )
            if key in total_by_accounts:
                amount_by_accounts[key][product] -= balance
        for (account_id, product_id), balance in extra.items():
            account = Account.browse(account_id)
            key = (
                account.account_stock_variation_id.id,
                account.account_stock_expense_id.id,
            )
            if account in accounts and key in total_by_accounts:
                product = self.env["product.product"].browse(product_id)
                amount_by_accounts[key][product] -= balance
        for (variation_account, product), balance in existing.items():
            for key in total_by_accounts:
                if key[0] == variation_account.id:
                    amount_by_accounts[key][product] += balance

        label = self.env._("Closing: Stock Variation Over Period")
        new_vals_list = []
        for (variation_id, expense_id), total in total_by_accounts.items():
            new_vals_list += self._split_inventory_aml_vals_per_product(
                Account.browse(expense_id),
                Account.browse(variation_id),
                total,
                amount_by_accounts[variation_id, expense_id],
                label,
            )
        return new_vals_list

    def _get_location_valuation_vals(self, at_date=None, location_domain=False):
        context = self.env.context
        if not (
            context.get("location_valuation_per_product")
            or context.get("stock_variation_per_product")
        ):
            return super()._get_location_valuation_vals(at_date, location_domain)
        return self._get_location_valuation_vals_per_product(at_date, location_domain)

    def _get_location_valuation_vals_per_product(
        self, at_date=None, location_domain=False
    ):
        """_get_location_valuation_vals(), with the lines per product.

        Copy of stock_account/models/res_company.py _get_location_valuation_vals
        (Odoo 20.0 a3927d0399): same moves and accounts as standard (no parent
        walk for the category account), only grouped by product as well. Check
        it against the standard method on upgrades;
        test_closing_per_product.test_location_reclassification compares the
        totals per account.
        """
        location_domain = Domain.AND(
            [
                location_domain or [],
                [("valuation_account_id", "!=", False)],
                [("company_id", "=", self.id)],
            ]
        )
        valued_location = self.env["stock.location"].search(location_domain)
        last_closing_date = self._get_last_closing_date()
        moves_base_domain = Domain(
            [
                ("product_id.is_storable", "=", True),
                ("product_id.valuation", "=", "periodic"),
            ]
        )
        if last_closing_date:
            moves_base_domain &= Domain([("date", ">", last_closing_date)])
        if at_date:
            moves_base_domain &= Domain(
                [("date", "<=", self._to_datetime_upper_bound(at_date))]
            )
        moves_in = self.env["stock.move"]._read_group(
            Domain(
                [
                    ("is_out", "=", True),
                    ("company_id", "=", self.id),
                    ("location_dest_id", "in", valued_location.ids),
                ]
            )
            & moves_base_domain,
            ["location_dest_id", "product_category_id", "product_id"],
            ["value:sum"],
        )
        moves_out = self.env["stock.move"]._read_group(
            Domain(
                [
                    ("is_in", "=", True),
                    ("company_id", "=", self.id),
                    ("location_id", "in", valued_location.ids),
                ]
            )
            & moves_base_domain,
            ["location_id", "product_category_id", "product_id"],
            ["value:sum"],
        )
        account_balance = defaultdict(float)
        for moves, sign in ((moves_in, 1), (moves_out, -1)):
            for location, category, product, value in moves:
                stock_account = (
                    category.property_stock_valuation_account_id
                    or self.account_stock_valuation_id
                )
                key = (location.valuation_account_id, stock_account, product)
                account_balance[key] += sign * value

        amls_vals_list = []
        for (
            location_account,
            stock_account,
            product,
        ), balance in account_balance.items():
            if balance == 0:
                continue
            amls_vals_list += self._prepare_inventory_product_aml_vals(
                location_account,
                stock_account,
                balance,
                self.env._(
                    "Closing: Location Reclassification - [%(account)s]",
                    account=location_account.display_name,
                ),
                product,
            )
        return amls_vals_list
