from odoo.http import request, route

from odoo.addons.website_sale.controllers.variant import WebsiteSaleVariantController


class DispatchVariantController(WebsiteSaleVariantController):

    @route()
    def get_combination_info_website(
        self, product_template_id, product_id, combination, add_qty, uom_id=None, **kwargs
    ):
        """Add the dispatch message of the chosen combination, if the page asks for it."""
        info = super().get_combination_info_website(
            product_template_id, product_id, combination, add_qty, uom_id=uom_id, **kwargs)
        if kwargs.get('myndaris_dispatch'):
            html = ''
            if info['is_combination_possible']:
                template = request.env['product.template'].browse(info['product_template_id'])
                quantity = float(add_qty or 1)
                uom = template._get_available_uoms().filtered(lambda uom: uom.id == uom_id)
                if uom:
                    quantity = uom._compute_quantity(quantity, template.uom_id, round=False)
                html = template._myndaris_dt_render(
                    request.env.website,
                    request.env['product.product'].browse(info['product_id'] or []),
                    quantity,
                )
            info['myndaris_dispatch'] = html
        return info
