# Copyright 2026 360ERP (<https://www.360erp.com>)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).

from odoo import Command
from odoo.tests import new_test_user, tagged
from odoo.tools import SQL

from ..hooks import post_init_hook
from .common import TestStockValuationClosingCommon


@tagged("post_install", "-at_install")
class TestPostInitHook(TestStockValuationClosingCommon):
    """Updates made before the install get impact 0 and no entry."""

    def _last_value(self, product):
        return self.ProductValue.search(
            [("product_id", "=", product.id)], order="id desc", limit=1
        )

    def test_rows_before_install(self):
        product = self._create_product("Before Install", 10.0, 10.0)
        self._set_cost(product, 12.0, self.REVALUATION_DATE)
        cost_update = self._last_value(product)
        self.env.flush_all()
        self.env.cr.execute(
            SQL(
                "UPDATE product_value SET revaluation_amount = NULL WHERE id = %s",
                cost_update.id,
            )
        )
        self.env.invalidate_all()
        moves_before = self.env["account.move"].search_count([])

        post_init_hook(self.env)

        self.assertEqual(cost_update.revaluation_amount, 0.0)
        self.assertFalse(cost_update.account_move_id)
        self.assertEqual(self.env["account.move"].search_count([]), moves_before)

    def test_change_after_install_posts_its_entry(self):
        self._set_revaluation_account(self.category_revaluation_account)
        product = self._create_product("After Install", 10.0, 10.0)
        post_init_hook(self.env)
        self._set_cost(product, 12.0, self.REVALUATION_DATE)
        cost_update = self._last_value(product)
        self.assertEqual(cost_update.revaluation_amount, 20.0)
        self.assertTrue(cost_update.account_move_id)


@tagged("post_install", "-at_install")
class TestSettingsView(TestStockValuationClosingCommon):
    def test_settings_visible_to_the_accounting_administrator(self):
        # Enterprise's accountant module makes the accounting administrator
        # imply Bookkeeper, which implies Read-only. Undo that, to test an
        # administrator without Read-only as in Community.
        group_bookkeeper = self.env.ref("account.group_account_user")
        self.env.ref("account.group_account_manager").write(
            {"implied_ids": [Command.unlink(group_bookkeeper.id)]}
        )
        user = new_test_user(
            self.env,
            login="stock_valuation_admin",
            groups="base.group_user,base.group_system,stock.group_stock_manager,"
            "account.group_account_manager",
        )
        self.assertFalse(user.has_group("account.group_account_readonly"))
        arch = (
            self.env["res.config.settings"]
            .with_user(user)
            .get_views([(False, "form")])["views"]["form"]["arch"]
        )
        self.assertIn('name="stock_closing_per_product"', arch)
        self.assertIn('name="property_stock_revaluation_account"', arch)
