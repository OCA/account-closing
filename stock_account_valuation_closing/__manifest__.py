# Copyright 2024 360ERP (<https://www.360erp.com>)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).

{
    "name": "Stock Account Valuation Closing",
    "summary": "Stock revaluation account, stock closing per product and "
    "accruals of periodic and standard-cost products",
    "author": "360 ERP, Odoo Community Association (OCA)",
    "maintainers": ["CasVissers-360ERP"],
    "website": "https://github.com/OCA/account-closing",
    "category": "Warehouse Management",
    "version": "20.0.1.0.0",
    "development_status": "Beta",
    "license": "LGPL-3",
    "depends": [
        "stock_account",
        "purchase_stock",
        "sale_stock",
    ],
    "data": [
        "views/res_config_settings_views.xml",
        "views/product_views.xml",
        "views/product_product_views.xml",
        "views/product_value_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "stock_account_valuation_closing/static/src/stock_valuation/*",
        ],
    },
    "post_init_hook": "post_init_hook",
    "installable": True,
}
