from lxml import html

from odoo.tests import HttpCase, tagged

from odoo.addons.myndaris_free_shipping_bar.tests.common import FreeShippingBarCommon


@tagged('post_install', '-at_install')
class TestFreeShippingBarHttp(FreeShippingBarCommon, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The requests of the test must reach this website, even if there are others.
        cls.website.sequence = -1

    def test_cart(self):
        """An anonymous visitor sees the bar in the cart, and it follows the quantity."""
        self.carrier.country_ids = self.country_es
        self.website.company_id.country_id = self.country_es
        self.authenticate(None, None)
        self.make_jsonrpc_request('/shop/cart/add', {
            'product_template_id': self.product.product_tmpl_id.id,
            'product_id': self.product.id,
            'quantity': 1,
        })

        response = self.url_open('/shop/cart')
        self.assertEqual(response.status_code, 200)
        self.assertIn('width: 20%', response.text)
        self.assertIn("more to get free shipping.", response.text)
        self.assertIn("It depends on your delivery address.", response.text)

        page = html.fromstring(response.content)
        [cart_el] = page.xpath("//div[@id='shop_cart']")
        self.assertEqual(len(cart_el.xpath(
            "./div[contains(@class, 'o_myndaris_free_shipping_bar')]"
            "[contains(@class, 'js_cart_lines')]")), 1)
        # Outside of the cart: `website_sale` restarts the interactions that are inside of it.
        self.assertEqual(
            len(page.xpath("//div[contains(@class, 'o_myndaris_free_shipping_status')]")), 1)
        self.assertFalse(
            cart_el.xpath(".//div[contains(@class, 'o_myndaris_free_shipping_status')]"))

        order = self.env['sale.order'].search([
            ('website_id', '=', self.website.id), ('order_line.product_id', '=', self.product.id),
        ], order='id desc', limit=1)
        cart = self.make_jsonrpc_request('/shop/cart/update', {
            'line_id': order.order_line.id, 'product_id': self.product.id, 'quantity': 5,
        })
        self.assertIn('o_myndaris_free_shipping_reached', cart['website_sale.cart_lines'])
        self.assertIn("Your order gets free shipping.", cart['website_sale.cart_lines'])

    def test_empty_cart(self):
        """The cart page still works without products, and without the bar."""
        self.authenticate(None, None)
        response = self.url_open('/shop/cart')
        self.assertEqual(response.status_code, 200)
        self.assertIn("Your cart is empty!", response.text)
        self.assertNotIn('o_myndaris_free_shipping_text', response.text)

    def test_quick_reorder(self):
        """The bar is also updated when a customer adds a previous product from the cart page."""
        user = self._create_new_portal_user()
        user.partner_id.country_id = self.country_es
        self.authenticate('portal_user', 'portal_user')
        cart = self.make_jsonrpc_request('/shop/cart/quick_add', {
            'product_template_id': self.product.product_tmpl_id.id,
            'product_id': self.product.id,
            'quantity': 2,
        })
        self.assertIn('width: 40%', cart['website_sale.cart_lines'])
        self.assertIn("more to get free shipping.", cart['website_sale.cart_lines'])
