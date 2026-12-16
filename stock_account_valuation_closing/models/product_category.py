# Copyright 2025 360ERP (<https://www.360erp.com>)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).

from odoo import fields, models


class ProductCategory(models.Model):
    _inherit = "product.category"

    property_stock_revaluation_account = fields.Many2one(
        "account.account",
        string="Stock Revaluation Account",
        company_dependent=True,
        help="Account on which each cost update and value correction posts its "
        "inventory value change, right when it is made. A category without an "
        "account of its own uses the default of the Inventory settings; when the "
        "account is cleared on the category, the change stays on stock variation.",
    )
