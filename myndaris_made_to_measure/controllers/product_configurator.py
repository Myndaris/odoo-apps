from odoo.http import request

from odoo.addons.website_sale.controllers.product_configurator import WebsiteSaleProductConfiguratorController


class MtmProductConfiguratorController(WebsiteSaleProductConfiguratorController):

    def _should_show_product(self, product_template, parent_combination):
        """In the shop, the made-to-measure products are not offered as options: they need their own measures."""
        return super()._should_show_product(product_template, parent_combination) and not (
            request.is_frontend and product_template.mtm_enabled
        )

    def _get_basic_product_information(self, product_or_template, pricelist, combination, **kwargs):
        """Show the price of the measures that the visitor has entered."""
        if request.is_frontend and kwargs.get('mtm') and product_or_template.mtm_enabled:
            template = product_or_template.product_tmpl_id if product_or_template._name == 'product.product' else product_or_template
            product_or_template = product_or_template.with_context(**template._mtm_get_shop_context(kwargs['mtm']))
        return super()._get_basic_product_information(product_or_template, pricelist, combination, **kwargs)
