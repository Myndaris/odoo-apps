from odoo import models


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    def _is_reorder_allowed(self):
        """Override of `website_sale` to hide "Order Again" while the shop is closed."""
        website = self.env['website'].get_current_website()
        return super()._is_reorder_allowed() and not website._myndaris_is_shop_closed()
