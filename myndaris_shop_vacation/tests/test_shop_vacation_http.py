from lxml import html

from odoo.tests import HttpCase, JsonRpcException, tagged
from odoo.tools import mute_logger

from odoo.addons.myndaris_shop_vacation.tests.common import ShopVacationCommon


@tagged('post_install', '-at_install')
class TestShopVacationHttp(ShopVacationCommon, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The requests of the test must reach this website, even if there are others.
        cls.website.sequence = -1
        cls.website.myndaris_vacation_text = "Holiday until {end}"
        cls.cart.partner_id = cls.public_partner

    def _open_session(self, order):
        self.authenticate(None, None, session_extra={'sale_order_id': order.id})

    def _get_notices(self, url):
        response = self.url_open(url)
        self.assertEqual(response.status_code, 200)
        return html.fromstring(response.text).xpath(
            "//div[@id='wrap']/div[contains(concat(' ', @class, ' '), ' o_myndaris_vacation ')]")

    def test_notice(self):
        self._open_session(self.cart)
        urls = ('/shop', self.product.product_tmpl_id.website_url, '/shop/cart')
        for url in urls:
            self.assertFalse(self._get_notices(url), url)

        self._set_vacation()
        for url in urls:
            notices = self._get_notices(url)
            self.assertEqual(len(notices), 1, url)
            self.assertIn("Holiday until", notices[0].text_content())
            self.assertIn('o_myndaris_vacation_closed', notices[0].get('class'))
            self.assertNotIn('d-none', notices[0].get('class'))

        # Ready for pages that stay open or cached until the holiday starts
        self._set_vacation(mode='delayed', start=2, end=3)
        for url in urls:
            classes = self._get_notices(url)[0].get('class')
            self.assertIn('o_myndaris_vacation_delayed', classes)
            self.assertIn('d-none', classes)

    def test_cart_routes(self):
        self._open_session(self.cart)
        line = self.cart.order_line.filtered(lambda sol: sol.product_id == self.product)
        self._set_vacation()
        with mute_logger('odoo.http'), self.assertRaisesRegex(JsonRpcException, 'UserError'):
            self.make_jsonrpc_request('/shop/cart/add', {
                'product_template_id': self.product.product_tmpl_id.id,
                'product_id': self.product.id,
                'quantity': 1,
            })
        self.assertEqual(line.product_uom_qty, 5)

        data = self.make_jsonrpc_request('/shop/cart/update', {
            'line_id': line.id, 'product_id': self.product.id, 'quantity': 6,
        })
        self.assertEqual(data['quantity'], 5)
        self.assertIn("Holiday until", data['warning'])

        data = self.make_jsonrpc_request('/shop/cart/update', {
            'line_id': line.id, 'product_id': self.product.id, 'quantity': 4,
        })
        self.assertEqual(data['quantity'], 4)
        self.assertFalse(data['warning'])

    def test_cart_line_with_decimals(self):
        """Raising a line written by the staff does not remove its decimals."""
        self._open_session(self.cart)
        line = self.cart.order_line.filtered(lambda sol: sol.product_id == self.service_product)
        self._set_vacation()
        for quantity in (12.5, 0.5):
            line.product_uom_qty = quantity
            data = self.make_jsonrpc_request('/shop/cart/update', {
                'line_id': line.id,
                'product_id': self.service_product.id,
                'quantity': int(quantity) + 1,
            })
            self.assertEqual(data['quantity'], quantity)
            self.assertIn("Holiday until", data['warning'])
            line.invalidate_recordset()
            self.assertEqual(line.product_uom_qty, quantity)

    def test_checkout_redirects_to_cart(self):
        self._open_session(self.cart)
        self._set_vacation()
        for url in ('/shop/checkout', '/shop/address', '/shop/payment'):
            response = self.url_open(url)
            self.assertTrue(response.url.endswith('/shop/cart'), url)

    def test_free_order_is_not_confirmed(self):
        self.cart.order_line.price_unit = 0
        self._open_session(self.cart)
        self._set_vacation()
        response = self.url_open('/shop/payment/validate')
        self.assertTrue(response.url.endswith('/shop/cart'))
        self.assertEqual(self.cart.state, 'draft')

    def test_payment_is_refused(self):
        self._open_session(self.cart)
        self._set_vacation()
        access_token = self.cart._portal_ensure_token()
        # The page of the payment goes back to the cart, which shows the notice.
        data = self.make_jsonrpc_request(
            f'/shop/payment/transaction/{self.cart.id}', {'access_token': access_token})
        self.assertEqual(data['state'], 'error')
        self.assertEqual(data['redirect'], '/shop/cart')

        with (
            mute_logger('odoo.http'),
            self.assertRaisesRegex(JsonRpcException, 'ValidationError'),
        ):
            self.make_jsonrpc_request(
                f'/my/orders/{self.cart.id}/transaction', {'access_token': access_token})
        self.assertFalse(self.cart.transaction_ids)
