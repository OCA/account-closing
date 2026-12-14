# Copyright 2020 ACSONE SA/NV
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    include_start_end_dates_into_account_move_line_name = fields.Boolean(
        related="company_id.include_start_end_dates_into_account_move_line_name",
        readonly=False,
        help="If checked, append the start and end dates to the invoice line "
        "description so they appear on the invoice PDF.",
    )
