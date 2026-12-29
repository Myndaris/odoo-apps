from odoo.http import request, route

from odoo.addons.website_sale.controllers.main import WebsiteSale


class WebsiteSaleVacation(WebsiteSale):

    @route()
    def cart_update(self, *args, **kwargs):
        """Override of `website_sale` to explain in the cart, instead of in an error page, that
        the shop is closed."""
        if request.website._myndaris_is_shop_closed():
            return request.redirect('/shop/cart')
        return super().cart_update(*args, **kwargs)

    @route()
    def cart_update_json(
        self, product_id, line_id=None, add_qty=None, set_qty=None, **kwargs
    ):
        """Override of `website_sale` to keep the quantity of a line, with a warning, when the
        customer raises it in the cart while the shop is closed."""
        website = request.website
        warning = ''
        if line_id and isinstance(set_qty, (int, float)) and website._myndaris_is_shop_closed():
            line = website.sale_get_order().order_line.filtered(lambda sol: sol.id == line_id)
            if line and set_qty > line.product_uom_qty:
                # Adding nothing keeps the quantity; `set_qty` would remove its decimals.
                add_qty = set_qty = 0
                warning = website._myndaris_get_vacation_text()
        values = super().cart_update_json(
            product_id, line_id=line_id, add_qty=add_qty, set_qty=set_qty, **kwargs)
        if warning and 'notification_info' in values:
            values['notification_info']['warning'] = warning
        return values

    @route()
    def shop_payment_validate(self, sale_order_id=None, **post):
        """Override of `website_sale` to go back to the cart when a free order, which needs no
        payment, is confirmed while the shop is closed."""
        website = request.website
        if sale_order_id is None and website._myndaris_is_shop_closed():
            order_sudo = website.sale_get_order()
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
