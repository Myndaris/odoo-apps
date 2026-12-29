from odoo.tests import HttpCase, tagged

from odoo.addons.myndaris_free_shipping_bar.tests.common import FreeShippingBarCommon


@tagged('post_install', '-at_install')
class TestFreeShippingBarHttp(HttpCase, FreeShippingBarCommon):

    def test_cart(self):
        """An anonymous visitor sees the bar in the cart, and it follows the quantity."""
        self.carrier.country_ids = self.country_es
        self.website.company_id.country_id = self.country_es
        self.authenticate(None, None)
        self.make_jsonrpc_request('/shop/cart/update_json', {
            'product_id': self.product.id, 'add_qty': 1, 'display': False,
        })

        response = self.url_open('/shop/cart')
        self.assertEqual(response.status_code, 200)
        self.assertIn('o_myndaris_free_shipping_status', response.text)
        self.assertIn('width: 20%', response.text)
        self.assertIn("more to get free shipping.", response.text)
        self.assertIn("It depends on your delivery address.", response.text)

        order = self.env['sale.order'].search([
            ('website_id', '=', self.website.id), ('order_line.product_id', '=', self.product.id),
        ], order='id desc', limit=1)
        cart = self.make_jsonrpc_request('/shop/cart/update_json', {
            'product_id': self.product.id, 'line_id': order.order_line.id, 'set_qty': 5,
        })
        self.assertIn('o_myndaris_free_shipping_reached', cart['website_sale.cart_lines'])
        self.assertIn("Your order gets free shipping.", cart['website_sale.cart_lines'])
