# Copyright 2023 Sergio Corato
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo import api, fields, models


class AccountMove(models.Model):
    _inherit = "account.move"

    start_date = fields.Date()
    end_date = fields.Date()

    def copy_data(self, default=None):
        # Follow the line fields' copy policy. In particular, when
        # account_invoice_start_end_dates_default excludes the original period,
        # copying the header would put it back on every new line. Credit notes
        # request the original business fields and keep their period.
        if not self.env.context.get("include_business_fields"):
            default = dict(default or {})
            line_fields = self.env["account.move.line"]._fields
            for name in ("start_date", "end_date"):
                if not line_fields[name].copy:
                    default.setdefault(name, False)
        # Let account build the copy, including its journal items, with these defaults.
        return super().copy_data(default=default)

    def _get_invoice_line_dates(self, product):
        # A partial header must not create an incomplete period on the line.
        if (
            self.start_date
            and self.end_date
            and (self.company_id.apply_dates_all_lines or product.must_have_dates)
        ):
            return {"start_date": self.start_date, "end_date": self.end_date}
        return {}

    @api.onchange("start_date", "end_date")
    def _onchange_dates(self):
        # Unsaved invoice lines are not necessarily in line_ids yet.
        self.invoice_line_ids._apply_dates_from_move()


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    @api.onchange("product_id", "company_id", "display_type")
    def _apply_dates_from_move(self):
        for line in self:
            if line.display_type == "product" and not (
                line.start_date or line.end_date
            ):
                # The base ORM updates the form's pseudo-record without saving it.
                line.update(line.move_id._get_invoice_line_dates(line.product_id))

    def _prepare_create_values(self, vals_list):
        # Let account resolve display_type first: it may be missing from ORM
        # commands, even for tax and payment term lines.
        prepared = super()._prepare_create_values(vals_list)
        for source, vals in zip(vals_list, prepared, strict=False):
            # An explicit line period, even a partial one, takes precedence.
            # For an empty line the header is more specific than the invoice
            # date precomputed by account_invoice_start_end_dates_default.
            if (
                vals["display_type"] != "product"
                or source.get("start_date")
                or source.get("end_date")
            ):
                continue
            # The base ORM resolves the parent to read its period and company.
            move = self.env["account.move"].browse(vals["move_id"])
            # account.move._reverse_moves copies both date keys, even when empty.
            # Key presence distinguishes that copy from a later create that omitted
            # them; include_business_fields and reversed_entry_id mark the reversal.
            if (
                self.env.context.get("include_business_fields")
                and "start_date" in source
                and "end_date" in source
                and move.reversed_entry_id
            ):
                continue
            # The base ORM also accepts an empty product for free-text lines.
            product = self.env["product.product"].browse(vals.get("product_id"))
            vals.update(move._get_invoice_line_dates(product))
        return prepared
