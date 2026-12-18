# Copyright 2026 Akretion
# @author Guillaume MASSON <guillaume.masson@akretion.com>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import models


class AccountCutoff(models.Model):
    _inherit = "account.cutoff"

    def _get_cutoff_picking_type_codes(self):
        return super()._get_cutoff_picking_type_codes() + ["dropship"]
