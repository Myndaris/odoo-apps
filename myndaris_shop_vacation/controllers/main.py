from odoo.http import request, route

from odoo.addons.website_sale.controllers.main import WebsiteSale


class WebsiteSaleVacation(WebsiteSale):

    @route()
    def shop_payment_validate(self, sale_order_id=None, **post):
        """Override of `website_sale` to go back to the cart when a free order, which needs no
        payment, is confirmed while the shop is closed."""
        if sale_order_id is None and request.website._myndaris_is_shop_closed():
            order_sudo = request.cart
            if order_sudo and order_sudo.state == 'draft' and not order_sudo.amount_total:
                return request.redirect('/shop/cart')
        return super().shop_payment_validate(sale_order_id=sale_order_id, **post)

    def _check_cart(self, order_sudo):
        """Override of `website_sale` to keep customers out of every step of the checkout while
        the shop is closed. The cart shows the notice."""
        if redirection := super()._check_cart(order_sudo):
            return redirection
        if request.website._myndaris_is_shop_closed():
            return request.redirect('/shop/cart')
