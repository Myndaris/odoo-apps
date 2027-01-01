from odoo import fields, models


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
            or self._is_not_sellable_line()
            or self.order_id.pricelist_id != website.pricelist_id
        ):
            return ''

        template = self.product_template_id
        product = self.product_id.with_context(**self._get_product_price_context())
        tiers = template._myndaris_pt_get_tiers(product)
        # Only with Website Stock: do not ask for units that cannot be bought.
        maximum = self._get_max_line_qty() if hasattr(self, '_get_max_line_qty') else None
        if maximum is not None:
            tiers = [tier for tier in tiers if tier['min'] <= maximum]
        message = website._myndaris_pt_get_message(tiers, quantity)
        if not message:
            return ''

        # A line can have a price of its own (an offer, a price agreed by the seller...) that does
        # not follow the pricelist. Nothing can be promised about it.
        info = template._get_additionnal_combination_info(
            product, quantity, fields.Date.context_today(self), website)
        total = template._myndaris_pt_get_total(product, quantity, info)
        if self.currency_id.compare_amounts(total, self._get_cart_display_price()):
            return ''
        return message
