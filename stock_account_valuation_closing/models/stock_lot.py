# Copyright 2026 360ERP (<https://www.360erp.com>)
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl.html).

from odoo import models


class StockLot(models.Model):
    _inherit = "stock.lot"

    def _change_standard_price(self, old_price):
        """Also record the cost change of a lot of a standard-cost product.

        Odoo only records it for AVCO lots, while the value of a standard-cost
        lot is its cost times its quantity: the change has to reach the closing.
        The record holds its impact and does not replay the valuation: Odoo
        does not either when a standard lot cost changes, and a replay would
        value the moves of all lots at the product cost.
        """
        res = super()._change_standard_price(old_price)
        product_values = []
        for lot in self:
            product = lot.product_id
            old_cost = old_price.get(lot) or 0.0
            new_cost = lot.standard_price
            if (
                not product.lot_valuated
                or product.cost_method != "standard"
                or new_cost == old_cost
            ):
                continue
            company = product.company_id or self.env.company
            valuation_context = (
                product.with_company(company)._with_valuation_context().env.context
            )
            quantity = lot.with_context(**valuation_context).product_qty
            product_values.append(
                {
                    "product_id": product.id,
                    "lot_id": lot.id,
                    "quantity": quantity,
                    "old_cost": old_cost,
                    "new_cost": new_cost,
                    "old_value": old_cost * quantity,
                    "new_value": new_cost * quantity,
                    "value": new_cost,
                    "revaluation_amount": company.currency_id.round(
                        (new_cost - old_cost) * quantity
                    ),
                    "company_id": company.id,
                    "description": self.env._(
                        "%(lot)s cost update from %(old_value)s to %(new_value)s "
                        "for %(quantity)s by %(user)s",
                        lot=lot.name,
                        old_value=old_cost,
                        new_value=new_cost,
                        quantity=quantity,
                        user=self.env.user.name,
                    ),
                }
            )
        self.env["product.value"].sudo().with_context(
            skip_product_value_replay=True
        ).create(product_values)
        return res
