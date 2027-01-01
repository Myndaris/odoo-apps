from odoo.http import request, route

from odoo.addons.myndaris_made_to_measure.models.sale_order import MeasuresRequired
from odoo.addons.website_sale.controllers.main import WebsiteSale


class MtmCart(WebsiteSale):

    @route()
    def cart_update(self, *args, **kwargs):
        """Without the measures of a product, open the page where they are entered."""
        try:
            return super().cart_update(*args, **kwargs)
        except MeasuresRequired as error:
            return request.redirect(error.context['mtm_url'])
