# Copyright 2026 360ERP (<https://www.360erp.com>)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).

from lxml import etree

from odoo import Command
from odoo.tests import new_test_user, tagged

from .common import TestStockValuationClosingCommon


@tagged("post_install", "-at_install")
class TestSettingsViews(TestStockValuationClosingCommon):
    """Where the settings of the module are shown, and to whom (request 1861)."""

    def _arch(self, model, user):
        arch = self.env[model].with_user(user).get_views([(False, "form")])["views"]
        return etree.fromstring(arch["form"]["arch"])

    def _setting_fields(self, arch, setting_id):
        return [
            field.get("name")
            for field in arch.xpath(f"//setting[@id='{setting_id}']//field")
        ]

    def _without_readonly_from_manager(self):
        """Enterprise's accountant module makes the accounting administrator imply
        Bookkeeper, which implies Read-only. Undo that, to get an administrator
        without Read-only as in Community or with stock_accountant alone."""
        group_bookkeeper = self.env.ref("account.group_account_user")
        self.env.ref("account.group_account_manager").write(
            {"implied_ids": [Command.unlink(group_bookkeeper.id)]}
        )

    def test_inventory_settings_without_accounting_role(self):
        """Inventory > Configuration > Settings > Valuation shows the stock
        valuation account, the revaluation account and the closing per product
        to whoever can open the settings, also without an Accounting role."""
        user = new_test_user(
            self.env,
            login="stock_valuation_settings",
            groups="base.group_user,base.group_system,stock.group_stock_manager",
        )
        self.assertFalse(user.has_group("account.group_account_readonly"))
        self.assertFalse(user.has_group("account.group_account_manager"))
        arch = self._arch("res.config.settings", user)
        valuation_block = arch.xpath("//block[@name='valuation_setting_container']")
        self.assertTrue(valuation_block)
        block_fields = [field.get("name") for field in valuation_block[0].iter("field")]
        for field_name in (
            "stock_closing_valuation_account_id",
            "property_stock_revaluation_account",
            "stock_closing_per_product",
        ):
            self.assertIn(field_name, block_fields)

    def test_stock_valuation_account_setting(self):
        """The stock valuation account of the settings is the company default
        of the closing."""
        settings = self.env["res.config.settings"].create(
            {"stock_closing_valuation_account_id": self.stock_valuation_account.id}
        )
        settings.execute()
        self.assertEqual(
            self.env.company.account_stock_valuation_id, self.stock_valuation_account
        )

    def test_accounting_settings_default_revaluation_account(self):
        """Accounting > Configuration > Settings shows the default revaluation
        account next to the other default product accounts."""
        user = new_test_user(
            self.env,
            login="stock_valuation_accounting",
            groups="base.group_user,base.group_system,account.group_account_user,"
            "account.group_account_manager",
        )
        arch = self._arch("res.config.settings", user)
        self.assertIn(
            "property_stock_revaluation_account",
            self._setting_fields(arch, "product_accounts"),
        )

    def test_category_revaluation_account_for_accounting_administrator(self):
        """The product category shows its Stock Revaluation Account to the
        accounting administrator, also without Read-only."""
        self._without_readonly_from_manager()
        user = new_test_user(
            self.env,
            login="stock_valuation_category",
            groups="base.group_user,product.group_product_manager,"
            "account.group_account_manager",
        )
        self.assertFalse(user.has_group("account.group_account_readonly"))
        arch = self._arch("product.category", user)
        page = arch.xpath("//page[@name='accounting']")
        self.assertTrue(page, "The Accounting tab should be shown.")
        page_fields = [field.get("name") for field in page[0].iter("field")]
        self.assertIn("property_stock_revaluation_account", page_fields)
        self.assertIn("property_stock_valuation_account_id", page_fields)

    def test_category_revaluation_account_for_read_only(self):
        """Read-only users still see it, as the rest of the Accounting tab."""
        user = new_test_user(
            self.env,
            login="stock_valuation_readonly",
            groups="base.group_user,account.group_account_readonly",
        )
        arch = self._arch("product.category", user)
        self.assertTrue(
            arch.xpath("//field[@name='property_stock_revaluation_account']")
        )

    def test_category_hidden_without_accounting(self):
        """Users without accounting rights still do not see the accounts."""
        user = new_test_user(
            self.env,
            login="stock_valuation_no_accounting",
            groups="base.group_user,product.group_product_manager",
        )
        arch = self._arch("product.category", user)
        self.assertFalse(arch.xpath("//page[@name='accounting']"))
