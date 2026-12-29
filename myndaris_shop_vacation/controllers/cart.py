from odoo.http import route

from odoo.addons.website_sale.controllers.cart import Cart


class CartVacation(Cart):

    @route()
    def update_cart(self, line_id, quantity, product_id=None, **kwargs):
        """Override of `website_sale` to keep the quantity of a line, with a warning, when the
        customer raises it in the cart while the shop is closed."""
        kwargs['myndaris_warn_if_closed'] = True
        return super().update_cart(line_id, quantity, product_id=product_id, **kwargs)
