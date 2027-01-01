from odoo.http import request, route

from odoo.addons.website_sale.controllers.variant import WebsiteSaleVariantController


class PriceTiersVariantController(WebsiteSaleVariantController):

    @route()
    def get_combination_info_website(
        self, product_template_id, product_id, combination, add_qty, uom_id=None, **kwargs
    ):
        """Add the quantity prices of the chosen combination, if the page asks for them."""
        info = super().get_combination_info_website(
            product_template_id, product_id, combination, add_qty, uom_id=uom_id, **kwargs)
        if kwargs.get('myndaris_price_tiers'):
            html = ''
            if info['is_combination_possible']:
                template = request.env['product.template'].browse(info['product_template_id'])
                html = template._myndaris_pt_render(
                    request.env['product.template.attribute.value'].browse(combination),
                    info['product_id'],
                    uom_id=uom_id,
                )
            info['myndaris_price_tiers'] = html
        return info
