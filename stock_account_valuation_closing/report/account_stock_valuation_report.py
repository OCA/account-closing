# Copyright 2026 360ERP (<https://www.360erp.com>)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).

from collections import defaultdict

from odoo import api, models


class StockValuationReport(models.AbstractModel):
    _inherit = "account.stock.valuation.report"

    @api.model
    def get_report_values(self, date=False, per_product=False):
        """``per_product``: show the stock variation per product (toggle of the
        report), as the stock closing per product would post it."""
        report = self
        if per_product:
            report = self.with_context(stock_variation_per_product=True)
        return super(StockValuationReport, report).get_report_values(date=date)

    def _get_report_data(self, date=False, product_category=False, warehouse=False):
        report_data = super()._get_report_data(
            date=date, product_category=product_category, warehouse=warehouse
        )
        if self.env.context.get("stock_variation_per_product"):
            report_data["stock_variation_per_product"] = True
            self._set_stock_variation_product_lines(report_data)
        self._add_missing_accounts(report_data)
        return report_data

    def _add_missing_accounts(self, report_data):
        """Name every account of the report.

        Standard only reads the stock valuation and accrual accounts: the stock
        variation account (or the company expense account) shows as a line
        without name, and so does a stock account of another company (a product
        of another company, or a category default of another company), whose
        product lines then hang under an unnamed line. sudo: only the code and
        name are read, to show the configuration as it is.
        """
        accounts_by_id = report_data["accounts_by_id"]
        account_ids = {
            line["account_id"]
            for line in report_data["stock_variation"]["lines"]
            if line.get("account_id")
        }
        for key in ("initial_balance", "ending_stock"):
            account_ids |= set(report_data[key]["lines_by_account_id"])
        missing_ids = account_ids - set(accounts_by_id)
        if missing_ids:
            accounts_by_id.update(
                {
                    vals["id"]: vals
                    for vals in self.env["account.account"]
                    .sudo()
                    .search_read(
                        [("id", "in", list(missing_ids))],
                        ["id", "name", "code", "display_name"],
                    )
                }
            )

    def _get_balance_lines_by_account(self, vals_list):
        """With ``stock_variation_per_product``, the stock variation lines come
        from res.company._split_stock_valuation_account_vals(): keep their balance
        per product next to the total per account."""
        lines = super()._get_balance_lines_by_account(vals_list)
        if not self.env.context.get("stock_variation_per_product"):
            return lines
        balance_by_account = defaultdict(lambda: defaultdict(float))
        for vals in vals_list:
            product_id = vals.get("product_id") or False
            balance_by_account[vals["account_id"]][product_id] += vals["balance"]
        for line in lines:
            line["balance_by_product"] = balance_by_account[line["account_id"]]
        return lines

    def _set_stock_variation_product_lines(self, report_data):
        """Product lines under each stock valuation account of the stock variation,
        largest amount first, then the line without product (journal items without
        product)."""
        valuation_account_ids = set(
            report_data["initial_balance"]["lines_by_account_id"]
        ) | set(report_data["ending_stock"]["lines_by_account_id"])
        currency = self.env.company.currency_id
        lines = report_data["stock_variation"]["lines"]
        balance_by_account = {
            line["account_id"]: line.pop("balance_by_product", {}) for line in lines
        }
        product_ids = {
            product_id
            for account_id, balance_by_product in balance_by_account.items()
            if account_id in valuation_account_ids
            for product_id in balance_by_product
            if product_id
        }
        names = {
            product.id: product.display_name
            for product in self.env["product.product"].browse(product_ids)
        }
        for line in lines:
            account_id = line["account_id"]
            if account_id not in valuation_account_ids:
                continue
            balance_by_product = {
                product_id: currency.round(balance)
                for product_id, balance in balance_by_account[account_id].items()
                if not currency.is_zero(balance)
            }
            remainder = balance_by_product.pop(False, 0.0)
            product_lines = [
                self._get_stock_variation_product_line(
                    account_id, product_id, names[product_id], balance
                )
                for product_id, balance in sorted(
                    balance_by_product.items(), key=lambda item: -abs(item[1])
                )
            ]
            if remainder:
                product_lines.append(
                    self._get_stock_variation_product_line(
                        account_id, False, self.env._("Without product"), remainder
                    )
                )
            if product_lines:
                line["lines"] = product_lines

    def _get_stock_variation_product_line(self, account_id, product_id, name, balance):
        return {
            "account_id": account_id,
            "product_id": product_id,
            "display_name": name,
            "debit": max(0, balance),
            "credit": -balance if balance < 0 else 0,
        }
