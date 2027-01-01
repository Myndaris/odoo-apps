from odoo import models
from odoo.http import request


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    def _myndaris_pt_get_cart_message(self):
        """Return how many more units the customer has to add to pay less, or an empty text."""
        self.ensure_one()
        website = self.order_id.website_id
        quantity = self.product_uom_qty
        if (
            not website.myndaris_pt_in_cart
            # A seller can leave a line without units.
            or quantity <= 0
            or self.combo_item_id
            or not self._is_sellable()
            or self.order_id.pricelist_id != request.pricelist
        ):
            return ''

        template = self.product_template_id
        product = self.product_id.with_context(**self._get_product_price_context())
        tiers = template._myndaris_pt_get_tiers(product, self.product_uom_id)
        # Do not ask for units that cannot be bought.
        available = self._get_max_available_qty()
        if available is not None:
            maximum = quantity + product.uom_id._compute_quantity(
                available, self.product_uom_id, round=False)
            tiers = [tier for tier in tiers if tier['min'] <= maximum]
        message = website._myndaris_pt_get_message(tiers, quantity)
        if not message:
            return ''

        # A line can have a price of its own (an offer, a price agreed by the seller...) that does
        # not follow the pricelist. Nothing can be promised about it.
        info = template.with_context(
            product.env.context, website_sale_product_page=False,
        )._get_additional_combination_info(
            product, quantity, self.product_uom_id, website, request.pricelist,
            request.fiscal_position)
        total = template._myndaris_pt_get_total(product, quantity, self.product_uom_id, info)
        if self.currency_id.compare_amounts(total, self._get_cart_display_price()):
            return ''
        return message
