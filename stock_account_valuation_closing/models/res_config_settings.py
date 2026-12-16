# Copyright 2025 360ERP (<https://www.360erp.com>)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).

from odoo import api, fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    property_stock_revaluation_account = fields.Many2one(
        comodel_name="account.account",
        string="Stock Revaluation Account",
        check_company=True,
        compute="_compute_property_stock_revaluation_account",
        inverse="_inverse_property_stock_revaluation_account",
        help="Account on which cost updates and value corrections post their "
        "inventory value change, for the categories without a specific account.",
    )

    # Enterprise shows the same company field in the Accounting settings
    # (account_accountant: stock_valuation_account_id); Community nowhere.
    stock_closing_valuation_account_id = fields.Many2one(
        related="company_id.account_stock_valuation_id",
        string="Default Stock Valuation Account",
        readonly=False,
        check_company=True,
    )

    stock_closing_per_product = fields.Boolean(
        related="company_id.stock_closing_per_product", readonly=False
    )

    @api.depends("company_id")
    def _compute_property_stock_revaluation_account(self):
        """Read the company fallback of the category field from ir.default."""
        for settings in self:
            account_id = (
                self.env["ir.default"]
                .sudo()
                ._get(
                    "product.category",
                    "property_stock_revaluation_account",
                    company_id=settings.company_id.id,
                )
            )
            settings.property_stock_revaluation_account = account_id or False

    def _inverse_property_stock_revaluation_account(self):
        for settings in self:
            self.env["ir.default"].sudo().set(
                "product.category",
                "property_stock_revaluation_account",
                settings.property_stock_revaluation_account.id or False,
                company_id=settings.company_id.id,
            )
