from odoo.http import request, route
from odoo.tools.misc import format_amount

from odoo.addons.website_sale.controllers.variant import WebsiteSaleVariantController


class MtmVariantController(WebsiteSaleVariantController):

    @route()
    def get_combination_info_website(self, product_template_id, product_id, combination, add_qty, **kwargs):
        """Calculate the price of the measures that the visitor has entered."""
        template = request.env['product.template'].browse(product_template_id and int(product_template_id)).exists()
        mtm = kwargs.pop('mtm', None)
        if not template or not template.mtm_enabled:
            return super().get_combination_info_website(product_template_id, product_id, combination, add_qty, **kwargs)

        values, errors = template._mtm_read_shop_values(mtm)
        if not errors:
            request.update_context(**template._mtm_get_shop_context(mtm))
        info = super().get_combination_info_website(product_template_id, product_id, combination, add_qty, **kwargs)
        info['mtm'] = {'errors': errors, 'status': '', 'extras': {}}
        if not errors:
            width, height = values['mtm_width'], values['mtm_height']
            currency = request.website.currency_id

            def get_price(extras):
                context = template._mtm_get_price_context(width, height, extras)
                return template.with_context(**context)._get_combination_info(
                    combination=request.env['product.template.attribute.value'].browse(combination),
                    product_id=product_id and int(product_id),
                    add_qty=float(add_qty or 1),
                    uom_id=kwargs.get('uom_id'),
                )['price']

            info['mtm'].update({
                # In a phone the price of the page is far above the measures
                'status': request.env._(
                    "Price for %(measures)s: %(price)s",
                    measures=template._mtm_get_description(width, height, values['mtm_uom']),
                    price=format_amount(request.env, info['price'], currency),
                ),
                'extras': template._mtm_get_extra_labels(values, get_price, currency),
            })
        return info
