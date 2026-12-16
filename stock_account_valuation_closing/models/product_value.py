# Copyright 2026 360ERP (<https://www.360erp.com>)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).

from datetime import datetime

from odoo import Command, api, fields, models
from odoo.exceptions import UserError

# Set while this module computes the inventory impact of product values: Odoo
# must not post or update their entries meanwhile (odoo/odoo#284174).
DEFER_ENTRIES = "stock_valuation_closing_defer_entries"


class ProductValue(models.Model):
    _inherit = "product.value"

    revaluation_amount = fields.Monetary(
        string="Inventory Impact",
        currency_field="currency_id",
        readonly=True,
        copy=False,
        help="Change of the inventory value caused by this update, computed when "
        "it was made. Posted right away on the revaluation account of the "
        "category, when it has one.",
    )

    @api.model_create_multi
    def create(self, vals_list):
        """Store the inventory impact of each update.

        A move correction or a lot cost change replays the valuation and has no
        history: its impact is the inventory value right after the change minus
        right before. For a lot that is the value of the lot (Odoo only replays
        that lot); for a move the value of the product, so move corrections are
        created one by one.

        Odoo corrects the journal entries of real-time moves itself: what that
        posts on stock valuation is no longer to be posted by the revaluation.
        """
        if sum(1 for vals in vals_list if self._needs_value_snapshot(vals)) > 1 and (
            any(vals.get("move_id") for vals in vals_list)
        ):
            records = self.browse()
            for vals in vals_list:
                records += self.create([vals])
            return records

        for vals in vals_list:
            if (
                not self._needs_value_snapshot(vals)
                and "revaluation_amount" not in vals
                # Odoo dates the cost set at product creation at datetime.min.
                and fields.Datetime.to_datetime(vals.get("date")) == datetime.min  # noqa: DTZ901
            ):
                # Cost set at product creation: nothing on hand at that date.
                vals["revaluation_amount"] = 0.0

        snapshot_indexes = [
            index
            for index, vals in enumerate(vals_list)
            if self._needs_value_snapshot(vals)
        ]
        value_before = self._get_inventory_value_snapshot(
            [vals_list[index] for index in snapshot_indexes]
        )
        posted_before = [
            self._get_posted_valuation(vals_list[index]) for index in snapshot_indexes
        ]
        records = super(
            ProductValue, self.with_context(**{DEFER_ENTRIES: True})
        ).create(vals_list)
        if snapshot_indexes:
            value_after = self._get_inventory_value_snapshot(
                [vals_list[index] for index in snapshot_indexes]
            )
            for index, before, after, posted in zip(
                snapshot_indexes, value_before, value_after, posted_before, strict=True
            ):
                record = records[index]
                posted = self._get_posted_valuation(vals_list[index]) - posted
                record.revaluation_amount = record.currency_id.round(
                    after - before - posted
                )
        for index, record in enumerate(records):
            if "revaluation_amount" not in vals_list[index] and (
                index not in snapshot_indexes
            ):
                record.revaluation_amount = record.currency_id.round(
                    record._get_cost_revaluation_amount()
                )
        records._sync_revaluation_moves()
        return records.with_env(self.env)

    def write(self, vals):
        """A new date or new cost changes the inventory impact, and the entry
        follows: for a cost update of the product by the cost formula at the new
        date, for a move correction or a lot cost change by the change of the
        inventory value the edit causes.

        Odoo allows the edit in the Valuation Adjustments list and replays the
        valuation once it posts the entries of product values itself
        (odoo/odoo#284174). Before that only code edits a product value, and a
        move correction keeps its impact: Odoo does not replay it.
        """
        if self.env.context.get(DEFER_ENTRIES) or not {"date", "new_cost"} & set(vals):
            return super().write(vals)
        if len(self) > 1:
            for record in self:
                record.write(vals)
            return True
        by_cost = self._is_cost_update()
        snapshot_vals = [self._get_snapshot_vals()]
        if not by_cost:
            before = self._get_inventory_value_snapshot(snapshot_vals)[0]
        res = super(ProductValue, self.with_context(**{DEFER_ENTRIES: True})).write(
            vals
        )
        if by_cost:
            amount = self._get_cost_revaluation_amount()
        else:
            after = self._get_inventory_value_snapshot(snapshot_vals)[0]
            amount = self.revaluation_amount + after - before
        amount = self.currency_id.round(amount)
        if self.currency_id.compare_amounts(amount, self.revaluation_amount):
            self.with_context(**{DEFER_ENTRIES: True}).revaluation_amount = amount
        self._sync_revaluation_moves()
        return res

    def action_create_or_update_account_moves(self):
        """Odoo posts and updates the entries of product values itself once
        odoo/odoo#284174 is merged: real-time only, on stock variation, for the
        valuation adjustment of Odoo. Leave the product values of a category
        with a revaluation account out of that: create() and write() of this
        module post and update their entries.

        Odoo calls this on every write, also of a description or when it replays
        the valuation. Nothing is posted here, because a product value without
        entry may be older than the revaluation account: its impact is already
        in a stock closing.

        Not called before that pull request.
        """
        others = self.filtered(lambda pv: not pv._get_revaluation_account())
        return super(ProductValue, others).action_create_or_update_account_moves()

    def _sync_revaluation_moves(self):
        """Post or update the journal entry of each revaluation.

        Stock valuation against the revaluation account of the category, so the
        next closing finds no difference for it. Dated at the change, in the
        company timezone; a date in a locked period is moved by
        account.move._post(), like for any other entry. Without a revaluation
        account nothing is posted: the closing puts the change on stock
        variation, as in standard. An entry whose amount becomes zero is
        deleted.
        """
        for company, product_values in self.sudo().grouped("company_id").items():
            vals_by_product_value = {}
            for product_value in product_values.with_company(company).with_context(
                **{DEFER_ENTRIES: True}
            ):
                if not product_value._get_revaluation_account():
                    continue
                if product_value.account_move_id:
                    product_value._update_revaluation_move()
                    continue
                vals = product_value._prepare_revaluation_move_vals()
                if vals:
                    vals_by_product_value[product_value] = vals
            if not vals_by_product_value:
                continue
            moves = (
                self.env["account.move"]
                .sudo()
                .with_company(company)
                .create(list(vals_by_product_value.values()))
            )
            moves._post(soft=False)
            for product_value, move in zip(vals_by_product_value, moves, strict=True):
                product_value.account_move_id = move

    def _update_revaluation_move(self):
        """Bring the posted entry in line with the amount and date."""
        self.ensure_one()
        move = self.account_move_id
        amount = self.revaluation_amount
        if self.currency_id.is_zero(amount):
            move.button_draft()
            self.account_move_id = False
            move.unlink()
            return
        valuation_account = self.product_id.with_company(
            self.company_id
        )._get_product_accounts()["stock_valuation"]
        date = self._get_revaluation_move_date()
        if move.date == date and all(
            self.currency_id.is_zero(
                line.balance
                - (amount if line.account_id == valuation_account else -amount)
            )
            for line in move.line_ids
        ):
            return
        move.button_draft()
        move.write(
            {
                "date": date,
                "line_ids": [
                    Command.update(
                        line.id,
                        {
                            "balance": amount
                            if line.account_id == valuation_account
                            else -amount
                        },
                    )
                    for line in move.line_ids
                ],
            }
        )
        move._post(soft=False)

    def _get_revaluation_account(self):
        self.ensure_one()
        product = self.product_id.with_company(self.company_id)
        if not product.is_storable:
            return self.env["account.account"]
        return product.categ_id.with_company(
            self.company_id
        ).property_stock_revaluation_account

    def _get_revaluation_move_date(self):
        self.ensure_one()
        return fields.Datetime.context_timestamp(
            self.with_context(tz=self.company_id._get_company_tz()), self.date
        ).date()

    def _prepare_revaluation_move_vals(self):
        self.ensure_one()
        company = self.company_id
        product = self.product_id.with_company(company)
        amount = self.revaluation_amount
        revaluation_account = self._get_revaluation_account()
        if company.currency_id.is_zero(amount) or not revaluation_account:
            return {}
        journal = company.account_stock_journal_id
        if not journal:
            raise UserError(
                self.env._(
                    "Please set the Journal for Inventory Valuation in the settings."
                )
            )
        valuation_account = product._get_product_accounts()["stock_valuation"]
        if not valuation_account:
            raise UserError(
                self.env._(
                    "Please set the Valuation Account for Inventory Valuation in "
                    "the settings."
                )
            )
        date = self._get_revaluation_move_date()
        ref = self.env._(
            "Revaluation: %(description)s",
            description=self.description or product.display_name,
        )
        line_vals = {"name": ref, "product_id": product.id}
        return {
            "move_type": "entry",
            "journal_id": journal.id,
            "company_id": company.id,
            "date": date,
            "ref": ref,
            "line_ids": [
                Command.create(
                    {**line_vals, "account_id": valuation_account.id, "balance": amount}
                ),
                Command.create(
                    {
                        **line_vals,
                        "account_id": revaluation_account.id,
                        "balance": -amount,
                    }
                ),
            ],
        }

    @api.model
    def _needs_value_snapshot(self, vals):
        return (vals.get("move_id") or vals.get("lot_id")) and (
            "revaluation_amount" not in vals
        )

    def _get_snapshot_vals(self):
        self.ensure_one()
        return {
            "move_id": self.move_id.id,
            "lot_id": self.lot_id.id,
            "product_id": self.product_id.id,
            "company_id": self.company_id.id,
        }

    @api.model
    def _get_inventory_value_snapshot(self, vals_list):
        """Inventory value of the product of each move, of each lot, or else of
        each product."""
        values = []
        for vals in vals_list:
            company = self.env["res.company"].browse(vals.get("company_id"))
            if vals.get("move_id"):
                move = self.env["stock.move"].browse(vals["move_id"])
                record, company = move.product_id, move.company_id
            elif vals.get("lot_id"):
                record = self.env["stock.lot"].browse(vals["lot_id"])
                company = company or record.company_id or self.env.company
            else:
                record = self.env["product.product"].browse(vals["product_id"])
                company = company or record.company_id or self.env.company
            record = (
                record.sudo()
                .with_company(company)
                .with_context(allowed_company_ids=company.ids)
            )
            record.invalidate_recordset(["total_value"])
            values.append(record)
        return [record.total_value for record in values]

    @api.model
    def _get_posted_valuation(self, vals):
        """Posted balance of the product of a move on its stock valuation account."""
        if not vals.get("move_id"):
            return 0.0
        move = self.env["stock.move"].sudo().browse(vals["move_id"])
        product = move.product_id.with_company(move.company_id)
        account = product._get_product_accounts()["stock_valuation"]
        return (
            self.env["account.move.line"]
            .sudo()
            ._read_group(
                [
                    ("account_id", "=", account.id),
                    ("product_id", "=", product.id),
                    ("company_id", "=", move.company_id.id),
                    ("parent_state", "=", "posted"),
                ],
                aggregates=["balance:sum"],
            )[0][0]
            or 0.0
        )

    def _is_cost_update(self):
        """A cost update of the whole product (not of a move or a lot), whose
        impact follows from its costs; on a lot-valuated product the lots have
        the new cost once it is made, so only the snapshot can tell."""
        self.ensure_one()
        return not (self.move_id or self.lot_id or self.product_id.lot_valuated)

    def _get_cost_revaluation_amount(self):
        """Impact of a cost update of the product: new minus old unit cost times
        the valued quantity on hand at the date of the update.

        Lots of a lot-valuated product can have their own cost: the update
        replaces it on each lot. Called when the update is created, before Odoo
        writes the new cost on the lots.
        """
        self.ensure_one()
        product = (
            self.product_id.sudo()
            .with_company(self.company_id)
            .with_context(allowed_company_ids=self.company_id.ids, to_date=self.date)
            ._with_valuation_context()
        )
        if product.lot_valuated:
            lots = self.env["stock.lot"].search([("product_id", "=", product.id)])
            return sum(
                (self.new_cost - lot.standard_price) * lot.product_qty
                for lot in lots.with_env(product.env)
            )
        return (self.new_cost - self.old_cost) * product.qty_available

    @api.model
    def _init_revaluation_amount(self):
        """Mark the updates made before the install as already accounted for.

        They are in the stock valuation of the closings (or of the 19.0
        module) made so far; any gap left goes to stock variation at the next
        closing, as in standard. Only changes made after the install post a
        revaluation entry.
        """
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE product_value SET revaluation_amount = 0"
            " WHERE revaluation_amount IS NULL"
        )
        self.env.invalidate_all()
