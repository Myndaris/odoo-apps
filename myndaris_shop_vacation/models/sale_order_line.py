from odoo import models


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    def _is_reorder_allowed(self):
        """Override of `website_sale` to hide "Order Again" while the shop is closed."""
        return super()._is_reorder_allowed() and not self.env.website._myndaris_is_shop_closed()
