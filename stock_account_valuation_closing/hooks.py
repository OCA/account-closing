# Copyright 2026 360ERP (<https://www.360erp.com>)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).


def post_init_hook(env):
    """Updates made before the install get no revaluation entry."""
    env["product.value"]._init_revaluation_amount()
