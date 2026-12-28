# Copyright 2023 Sergio Corato
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

import time

from odoo import Command
from odoo.tests import Form, tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged("-at_install", "post_install")
class TestInvoiceStartEndDates(AccountTestInvoicingCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.inv_model = cls.env["account.move"]
        cls.account_revenue = cls.company_data["default_account_revenue"]
        cls.sale_journal = cls.company_data["default_journal_sale"]
        product_model = cls.env["product.product"]
        cls.maint_product = product_model.create(
            {"name": "Maintenance contract", "type": "service", "must_have_dates": True}
        )
        cls.insur_product = product_model.create(
            {"name": "Insurance contract", "type": "service", "must_have_dates": True}
        )
        cls.product = product_model.create({"name": "HD IPBX", "type": "consu"})
        cls.company = cls.env.company

    @staticmethod
    def _date(date):
        """convert MM-DD to current year date YYYY-MM-DD"""
        return time.strftime("%Y-" + date)

    def _create_invoice(self):
        invoice_lines = [
            {
                "product_id": self.maint_product,
                "name": "Maintenance IPBX 12 months",
                "price_unit": 2400,
                "quantity": 1,
                "start_date": self._date("01-01"),
                "end_date": self._date("12-31"),
            },
            {
                "product_id": self.insur_product,
                "name": "Maintenance phones 12 months",
                "price_unit": 12,
                "quantity": 10,
            },
            {
                "product_id": self.maint_product,
                "name": "Maintenance Fax 6 months",
                "price_unit": 120.75,
                "quantity": 1,
                "start_date": self._date("01-01"),
                "end_date": self._date("06-30"),
            },
            {
                "product_id": self.product,
                "name": "HD IPBX",
                "price_unit": 215.5,
                "quantity": 1,
            },
        ]
        invoice_form = Form(
            self.inv_model.with_context(
                default_move_type="out_invoice",
                default_date=self._date("01-01"),
            )
        )
        invoice_form.partner_id = self.partner_a
        invoice_form.journal_id = self.sale_journal
        invoice_form.start_date = self._date("03-01")
        invoice_form.end_date = self._date("05-31")
        for invoice_line in invoice_lines:
            with invoice_form.invoice_line_ids.new() as line_form:
                line_form.product_id = invoice_line["product_id"]
                line_form.name = invoice_line["name"]
                line_form.price_unit = invoice_line["price_unit"]
                line_form.quantity = invoice_line["quantity"]
                line_form.account_id = self.account_revenue
                if invoice_line.get("start_date"):
                    line_form.start_date = invoice_line["start_date"]
                if invoice_line.get("end_date"):
                    line_form.end_date = invoice_line["end_date"]
        return invoice_form.save()

    def _test_invoice(self):
        apply_dates_all_lines = self.company.apply_dates_all_lines
        invoice = self._create_invoice()
        # add line through create() to test the create override
        invoice.write(
            {
                "invoice_line_ids": [
                    Command.create(
                        {
                            "product_id": self.insur_product.id,
                            "name": "Insurance",
                            "price_unit": 100,
                            "quantity": 1,
                            "account_id": self.account_revenue.id,
                        }
                    ),
                    Command.create({"display_type": "line_section", "name": "Section"}),
                    Command.create({"display_type": "line_note", "name": "Note"}),
                ]
            }
        )
        invoice.action_post()
        # "All lines" does not include taxes, payment terms, sections or notes.
        for line in invoice.line_ids:
            if line.display_type != "product":
                self.assertFalse(line.start_date)
                self.assertFalse(line.end_date)
        for line in invoice.line_ids.filtered(
            lambda x: x.product_id == self.maint_product
        ):
            self.assertEqual(line.start_date.strftime("%Y-%m-%d"), self._date("01-01"))
        insur_lines = invoice.line_ids.filtered(
            lambda x: x.product_id == self.insur_product
        )
        self.assertEqual(len(insur_lines), 2)
        for line in insur_lines:
            self.assertEqual(line.start_date, invoice.start_date)
            self.assertEqual(line.end_date, invoice.end_date)
        for line in invoice.line_ids.filtered(lambda x: x.product_id == self.product):
            if not apply_dates_all_lines:
                self.assertFalse(line.start_date)
                self.assertFalse(line.end_date)
            else:
                self.assertEqual(line.start_date, invoice.start_date)
                self.assertEqual(line.end_date, invoice.end_date)
        invoice.button_draft()
        insur_lines[0].end_date = self._date("04-30")
        self.assertEqual(
            insur_lines[0].end_date.strftime("%Y-%m-%d"), self._date("04-30")
        )
        # Changing the header must preserve both manual and defaulted periods.
        periods = {line: (line.start_date, line.end_date) for line in invoice.line_ids}
        invoice.end_date = self._date("04-15")
        invoice._onchange_dates()
        for line, period in periods.items():
            self.assertEqual((line.start_date, line.end_date), period)

    def test_01_invoice_without_apply_dates(self):
        self.company.apply_dates_all_lines = False
        self._test_invoice()

    def test_02_invoice_with_apply_dates(self):
        self.company.apply_dates_all_lines = True
        self._test_invoice()

    def test_03_onchange_product(self):
        self.company.apply_dates_all_lines = False
        invoice_form = Form(
            self.inv_model.with_context(default_move_type="out_invoice")
        )
        invoice_form.partner_id = self.partner_a
        invoice_form.start_date = self._date("02-01")
        invoice_form.end_date = self._date("02-28")
        with invoice_form.invoice_line_ids.new() as line_form:
            line_form.product_id = self.insur_product
            self.assertEqual(
                line_form.start_date.strftime("%Y-%m-%d"), self._date("02-01")
            )
            self.assertEqual(
                line_form.end_date.strftime("%Y-%m-%d"), self._date("02-28")
            )
            # A price adjustment can refer to a different period from the invoice.
            line_form.start_date = self._date("01-01")
            line_form.end_date = self._date("01-31")
            period = line_form.start_date, line_form.end_date
            line_form.product_id = self.maint_product
            self.assertEqual((line_form.start_date, line_form.end_date), period)
        with invoice_form.invoice_line_ids.new() as line_form:
            line_form.product_id = self.product
            self.assertFalse(line_form.start_date)
        invoice_form.save()

    def _assert_same_periods(self, invoice, other):
        self.assertEqual(other.start_date, invoice.start_date)
        self.assertEqual(other.end_date, invoice.end_date)
        # Compare periods by line, independently of the order of copied records.
        self.assertCountEqual(
            [
                (line.name, line.start_date, line.end_date)
                for line in other.invoice_line_ids
            ],
            [
                (line.name, line.start_date, line.end_date)
                for line in invoice.invoice_line_ids
            ],
        )

    def test_04_duplicate_respects_line_date_policy(self):
        """Copy the header only when the original line periods are copied."""
        self.company.apply_dates_all_lines = True
        invoice = self._create_invoice()
        # The account module duplicates the invoice without requesting reversal data.
        new_invoice = invoice.copy()
        if "start_end_dates_from_invoice_date" not in self.company._fields:
            self._assert_same_periods(invoice, new_invoice)
            return

        # account_invoice_start_end_dates_default excludes stale periods even
        # when its company options are off.
        self.assertFalse(new_invoice.start_date)
        self.assertFalse(new_invoice.end_date)
        self.assertEqual(
            len(new_invoice.invoice_line_ids), len(invoice.invoice_line_ids)
        )
        for line in new_invoice.invoice_line_ids:
            self.assertFalse(line.start_date)
            self.assertFalse(line.end_date)

        # The new invoice date must still be available as a fallback.
        self.company.start_end_dates_from_invoice_date = True
        new_invoice.invoice_date = self._date("07-15")
        for line in new_invoice.invoice_line_ids:
            self.assertEqual(line.start_date, new_invoice.invoice_date)
            self.assertEqual(line.end_date, new_invoice.invoice_date)

    def test_05_credit_note_keeps_periods(self):
        """Reversals cover the original periods, including line exceptions."""
        self.company.apply_dates_all_lines = True
        invoice = self._create_invoice()
        # Post through account so the reversal starts from an actual invoice.
        invoice.action_post()
        # The account reversal flow requests business fields unlike a duplicate.
        credit_note = invoice._reverse_moves()
        self._assert_same_periods(invoice, credit_note)

    def test_06_header_after_unsaved_line(self):
        """Apply the complete header period to a line entered before it."""
        self.company.apply_dates_all_lines = True
        # Odoo's Form runs the invoice onchanges before any lines are saved.
        invoice = Form(self.inv_model.with_context(default_move_type="out_invoice"))
        invoice.partner_id = self.partner_a
        with invoice.invoice_line_ids.new() as line:
            line.product_id = self.product
        invoice.start_date = self._date("03-01")
        with invoice.invoice_line_ids.edit(0) as line:
            self.assertFalse(line.start_date)
            self.assertFalse(line.end_date)
        invoice.end_date = self._date("05-31")
        with invoice.invoice_line_ids.edit(0) as line:
            # Form returns header dates as strings and line dates as date objects.
            self.assertEqual(line.start_date.strftime("%Y-%m-%d"), invoice.start_date)
            self.assertEqual(line.end_date.strftime("%Y-%m-%d"), invoice.end_date)

    def test_07_period_priority_on_create(self):
        """An explicit line date wins over the header, then the invoice date."""
        self.company.apply_dates_all_lines = True
        if "start_end_dates_from_invoice_date" in self.company._fields:
            self.company.start_end_dates_from_invoice_date = True
        # The account ORM creates both lines without form onchanges or an
        # explicit display type, as happens on import.
        invoice = self.inv_model.create(
            {
                "move_type": "out_invoice",
                "partner_id": self.partner_a.id,
                "invoice_date": self._date("06-01"),
                "start_date": self._date("03-01"),
                "end_date": self._date("05-31"),
                "invoice_line_ids": [
                    Command.create({"product_id": self.product.id}),
                    Command.create(
                        {
                            "product_id": self.insur_product.id,
                            "start_date": self._date("01-01"),
                        }
                    ),
                ],
            }
        )
        empty, partial = invoice.invoice_line_ids
        self.assertEqual(empty.start_date, invoice.start_date)
        self.assertEqual(empty.end_date, invoice.end_date)
        self.assertEqual(partial.start_date.strftime("%Y-%m-%d"), self._date("01-01"))
        self.assertFalse(partial.end_date)

    def test_08_reverse_keeps_cleared_period_then_new_lines_use_header(self):
        """Copy an emptied period on reverse; later lines still use the header."""
        self.company.apply_dates_all_lines = True
        if "start_end_dates_from_invoice_date" in self.company._fields:
            self.company.start_end_dates_from_invoice_date = True
        invoice = self._create_invoice()
        # The fixture leaves invoice_date empty; use a date distinct from the header.
        invoice.invoice_date = self._date("06-15")
        line = invoice.invoice_line_ids.filtered(
            lambda invoice_line: invoice_line.product_id == self.product
        )
        self.assertEqual(line.start_date, invoice.start_date)
        self.assertEqual(line.end_date, invoice.end_date)
        # ORM write clears both dates on the saved optional-product line.
        line.write({"start_date": False, "end_date": False})
        # account posts the invoice so the reversal starts from a real document.
        invoice.action_post()
        self.assertFalse(line.start_date)
        self.assertFalse(line.end_date)
        # account.move._reverse_moves copies business fields with another date.
        credit_note = invoice._reverse_moves(
            default_values_list=[{"invoice_date": self._date("07-01")}]
        )
        self._assert_same_periods(invoice, credit_note)
        copied_lines = credit_note.invoice_line_ids
        # account write adds two ordinary lines on the reversed credit note.
        credit_note.write(
            {
                "invoice_line_ids": [
                    Command.create({"product_id": self.product.id}),
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "start_date": False,
                            "end_date": False,
                        }
                    ),
                ]
            }
        )
        new_lines = credit_note.invoice_line_ids - copied_lines
        self.assertEqual(len(new_lines), 2)
        for new_line in new_lines:
            self.assertEqual(new_line.start_date, credit_note.start_date)
            self.assertEqual(new_line.end_date, credit_note.end_date)
