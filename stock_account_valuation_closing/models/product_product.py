# Copyright 2026 360ERP (<https://www.360erp.com>)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).

from psycopg2.extras import Json

from odoo import api, fields, models
from odoo.models import Query
from odoo.tools import SQL

TOTAL_VALUE_SPECS = ("total_value:sum", "total_value:sum_currency")


class ProductProduct(models.Model):
    _inherit = "product.product"

    stock_valuation_account_id = fields.Many2one(
        "account.account",
        string="Stock Account",
        compute="_compute_stock_valuation_account_id",
        compute_sql="_compute_sql_stock_valuation_account_id",
        compute_sudo=True,
        help="Stock valuation account the stock closing uses for this product "
        "in the current company.",
    )

    @api.depends_context("company")
    @api.depends("categ_id")
    def _compute_stock_valuation_account_id(self):
        for product in self:
            product.stock_valuation_account_id = product._get_product_accounts()[
                "stock_valuation"
            ]

    def _compute_sql_stock_valuation_account_id(self, table):
        """SQL twin of ``_get_product_accounts()['stock_valuation']``: the nearest
        category up the hierarchy with an account (its own value for the current
        company, else the company default), else the product's company account."""
        ancestors = Query(self.env["product.category"].sudo(), alias="svc_anc")
        account = ancestors.table.property_stock_valuation_account_id
        ancestors.add_where(
            SQL(
                "%s = ANY(string_to_array(rtrim(%s, '/'), '/')::int[])",
                ancestors.table.id,
                table.product_tmpl_id.categ_id.parent_path,
            )
        )
        ancestors.add_where(SQL("%s IS NOT NULL", account))
        ancestors.order = SQL("length(%s) DESC", ancestors.table.parent_path)
        ancestors.limit = 1
        # Not table.product_tmpl_id.company_id.account_stock_valuation_id: its
        # compute_sql adds a join that fails when the expression is built twice
        # in one query (group by + order by).
        account_by_company = {
            str(company.id): company.account_stock_valuation_id.id
            for company in self.env["res.company"].sudo().search([])
        }
        return SQL(
            "COALESCE(%s, (%s::jsonb->>(%s)::text)::int4, %s)",
            ancestors.subselect(account),
            Json(account_by_company),
            table.product_tmpl_id.company_id,
            self.env.company.account_stock_valuation_id.id or None,
        )

    def _get_fifo_stack(self, *args, **kwargs):
        # Recording a standard lot cost change (stock.lot._change_standard_price)
        # must not replay the valuation of the lot.
        if self.env.context.get("skip_product_value_replay"):
            return [], 0
        return super()._get_fifo_stack(*args, **kwargs)

    def _correct_inventory_valuation(self, from_date):
        # Odoo replays a standard-cost product on a cost change without move
        # (odoo/odoo#284174): not for the cost of one lot, see _get_fifo_stack.
        if self.env.context.get("skip_product_value_replay"):
            return None
        return super()._correct_inventory_valuation(from_date)

    def _get_std_price_history_by_product(self, from_date):
        """The cost of a lot is no price change of the whole product."""
        history = super()._get_std_price_history_by_product(from_date)
        return {
            product: product_values.filtered(lambda pv: not pv.lot_id)
            for product, product_values in history.items()
        }

    def _read_group_select(self, table, aggregate_spec):
        # total_value is computed per context (to_date, warehouse, company): sum it
        # in Python over the records of each group, like stock.quant.value
        if aggregate_spec in TOTAL_VALUE_SPECS:
            return super()._read_group_select(table, "id:recordset")
        if aggregate_spec == "company_currency_id:array_agg_distinct":
            return SQL("ARRAY[%s]", self.env.company.currency_id.id)
        return super()._read_group_select(table, aggregate_spec)

    def _read_group_postprocess_aggregate(self, aggregate_spec, raw_values):
        if aggregate_spec in TOTAL_VALUE_SPECS:
            column = super()._read_group_postprocess_aggregate(
                "id:recordset", raw_values
            )
            # total_value is already in the currency of the current company
            return (sum(records.mapped("total_value")) for records in column)
        return super()._read_group_postprocess_aggregate(aggregate_spec, raw_values)
