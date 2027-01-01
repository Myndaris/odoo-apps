import json

from lxml import html

from odoo.exceptions import ValidationError
from odoo.fields import Command
from odoo.http import Request
from odoo.tests import HttpCase, JsonRpcException, tagged
from odoo.tools import mute_logger

from odoo.addons.myndaris_made_to_measure.models.sale_order import MeasuresRequired
from odoo.addons.myndaris_made_to_measure.tests.common import MadeToMeasureMixin
from odoo.addons.website_sale.tests.common import WebsiteSaleCommon


@tagged('post_install', '-at_install')
class TestMadeToMeasureShop(HttpCase, WebsiteSaleCommon, MadeToMeasureMixin):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The requests of the test must reach this website, even if there are others.
        cls.website.sequence = -1
        cls._create_mtm_products()
        (cls.blind + cls.glass + cls.rail).is_published = True
        cls.empty_cart.partner_id = cls.public_partner

    def setUp(self):
        super().setUp()
        self.authenticate(None, None, session_extra={'sale_order_id': self.empty_cart.id})

    def _get_measures(self, width=120, height=90, extras=None, **values):
        return {
            'template': self.blind.id, 'width': width, 'height': height,
            'extras': (extras or self.left).ids, 'reference': "", **values,
        }

    def _use_pricelist(self, **rule):
        """Sell in the shop with a pricelist that has this rule for all the products."""
        self.env.ref('base.group_user')._apply_group(self.env.ref('product.group_product_pricelist'))
        pricelist = self.env['product.pricelist'].create({
            'name': "Shop", 'website_id': self.website.id,
            'item_ids': [Command.create({'applied_on': '3_global', **rule})],
        })
        self.empty_cart.pricelist_id = pricelist
        self.authenticate(None, None, session_extra={
            'sale_order_id': self.empty_cart.id, 'website_sale_current_pl': pricelist.id,
        })

    def _get_info(self, mtm=None, product=None):
        product = product or self.blind
        return self.make_jsonrpc_request('/website_sale/get_combination_info', {
            'product_template_id': product.id, 'product_id': product.product_variant_id.id, 'combination': [],
            'add_qty': 1, **({'mtm': mtm} if mtm else {}),
        })

    def _add_to_cart(self, mtm=None, product=None, **values):
        product = product or self.blind
        self.make_jsonrpc_request('/shop/cart/update_json', {
            'product_template_id': product.id, 'product_id': product.product_variant_id.id, 'add_qty': 1,
            **({'mtm': mtm} if mtm else {}), **values,
        })

    def test_product_page(self):
        page = html.fromstring(self.url_open(self.blind.website_url).text)
        form = page.xpath("//div[contains(@class, 'o_mtm_form')]")[0]
        self.assertEqual([label.text_content().strip() for label in form.xpath(".//label")][:2], ["Width", "Height"])
        self.assertIn("40 to 200 cm", form.text_content())
        self.assertEqual(len(form.xpath(".//input[@type='radio']")), 2)
        self.assertEqual(len(form.xpath(".//input[@type='checkbox']")), 2)
        self.assertTrue(page.xpath("//span[contains(@class, 'o_mtm_from')]"))
        page = html.fromstring(self.url_open(self.product.product_tmpl_id.website_url).text)
        self.assertFalse(page.xpath("//div[contains(@class, 'o_mtm_form')] | //span[contains(@class, 'o_mtm_from')]"))

    def test_live_price(self):
        info = self._get_info()
        self.assertEqual(info['price'], 80)
        self.assertEqual(info['mtm']['errors'].keys(), {'width', 'height', 'extras'})

        info = self._get_info(self._get_measures(extras=self.left + self.blackout))
        self.assertEqual(info['price'], 110)
        self.assertFalse(info['mtm']['errors'])
        self.assertIn("120 cm", info['mtm']['status'])
        self.assertIn("110.00", info['mtm']['status'])
        self.assertIn("+", info['mtm']['extras'][str(self.motor.id)])
        self.assertNotIn(str(self.left.id), info['mtm']['extras'])

        info = self._get_info(self._get_measures(width=999))
        self.assertEqual(info['price'], 80)
        self.assertIn('width', info['mtm']['errors'])
        self.assertNotIn('mtm', self._get_info(product=self.product.product_tmpl_id))

    def test_extra_prices_follow_the_pricelist(self):
        self._use_pricelist(compute_price='percentage', percent_price=50)
        info = self._get_info(self._get_measures())
        self.assertEqual(info['price'], 50)
        self.assertIn("60.00", info['mtm']['extras'][str(self.motor.id)])

    def test_extra_prices_with_a_fixed_price(self):
        """With a fixed price per square metre, the extras still add their own amount."""
        edges, holes = self.env['myndaris.mtm.extra'].create([
            {'name': "Polished edges", 'product_tmpl_id': self.glass.id, 'kind': 'percent', 'amount': 10},
            {'name': "Holes", 'product_tmpl_id': self.glass.id, 'amount': 12},
        ])
        self._use_pricelist(compute_price='fixed', fixed_price=100)
        measures = {'template': self.glass.id, 'width': 1200, 'height': 600, 'extras': holes.ids, 'reference': ""}
        info = self._get_info(measures, self.glass)
        self.assertEqual(info['price'], 84)
        self.assertIn("7.20", info['mtm']['extras'][str(edges.id)])
        self.assertIn("12.00", info['mtm']['extras'][str(holes.id)])

    def test_extra_prices_are_differences(self):
        """A surcharge of the pricelist is paid once, so it is not part of any extra."""
        self._use_pricelist(compute_price='formula', base='list_price', price_surcharge=30)
        info = self._get_info(self._get_measures(extras=self.left + self.blackout))
        self.assertEqual(info['price'], 140)
        self.assertIn("10.00", info['mtm']['extras'][str(self.blackout.id)])
        self.assertIn("9.00", info['mtm']['extras'][str(self.guides.id)])

    def test_add_to_cart(self):
        self._add_to_cart(self._get_measures(), price_unit=1, mtm_width=1)
        self._add_to_cart(self._get_measures())
        line = self.empty_cart.order_line
        self.assertRecordValues(line, [{
            'mtm_width': 120, 'mtm_height': 90, 'mtm_uom': 'cm', 'price_unit': 100, 'product_uom_qty': 2,
        }])
        self.assertIn("Width 120 cm × Height 90 cm", line.name)

        for mtm in (
            self._get_measures(width=121),
            self._get_measures(extras=self.motor),
            self._get_measures(reference="Kitchen"),
        ):
            self._add_to_cart(mtm)
        self.assertEqual(self.empty_cart.order_line.mapped('product_uom_qty'), [2, 1, 1, 1])
        self.assertEqual(self.empty_cart.order_line.mapped('price_unit'), [100, 100, 220, 100])
        self.assertIn("Kitchen", self.url_open('/shop/cart').text)

    @mute_logger('odoo.http')
    def test_wrong_requests(self):
        foreign = self.env['myndaris.mtm.extra'].create({'name': "Holes", 'product_tmpl_id': self.glass.id})
        for mtm in (
            None,
            "nothing",
            [1, 2],
            {**self._get_measures(), 'template': self.glass.id},
            self._get_measures(width=201),
            self._get_measures(width=-120),
            self._get_measures(width="120"),
            self._get_measures(width=True),
            self._get_measures(width=200, height=200),
            self._get_measures(extras=self.guides),
            self._get_measures(extras=self.left + foreign),
        ):
            with self.subTest(mtm=mtm), self.assertRaisesRegex(JsonRpcException, 'MeasuresRequired'):
                self._add_to_cart(mtm)
        self.assertFalse(self.empty_cart.order_line)

    @mute_logger('odoo.http')
    def test_page_of_the_measures(self):
        """Without measures, the answer says in which page they are entered."""
        with self.assertRaises(MeasuresRequired) as error:
            self.empty_cart._mtm_get_cart_values(self.blind.product_variant_id, None)
        self.assertEqual(error.exception.context['mtm_url'], self.blind.website_url + '#mtm_title')

    def test_buy_without_measures(self):
        """The buttons that buy at once open the page of the product."""
        response = self.url_open('/shop/cart/update', allow_redirects=False, data={
            'product_id': self.blind.product_variant_id.id, 'add_qty': 1, 'csrf_token': Request.csrf_token(self),
        })
        self.assertIn(self.blind.website_url, response.headers['Location'])
        self.assertFalse(self.empty_cart.order_line)

    def test_sign_without_measures(self):
        """A quotation without its measures cannot be signed from the portal."""
        order = self.env['sale.order'].create({
            'partner_id': self.partner.id, 'require_signature': True, 'state': 'sent',
            'order_line': [Command.create({'product_id': self.blind.product_variant_id.id})],
        })
        signature = {
            'access_token': order._portal_ensure_token(), 'name': "Customer",
            'signature': 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
        }
        self.assertIn('error', self.make_jsonrpc_request(f'/my/orders/{order.id}/accept', signature))
        self.assertEqual(order.state, 'sent')
        order.order_line.write({'mtm_width': 120, 'mtm_height': 90, 'mtm_extra_ids': [Command.set(self.left.ids)]})
        self.assertNotIn('error', self.make_jsonrpc_request(f'/my/orders/{order.id}/accept', signature))
        self.assertTrue(order.signature)

    def test_reference_cannot_carry_links(self):
        self._add_to_cart(json.dumps(self._get_measures(reference="See https://bad.example.com/x <b>now</b> " + "a" * 90)))
        reference = self.empty_cart.order_line.mtm_reference
        self.assertLessEqual(len(reference), 60)
        for character in ":/.<>":
            self.assertNotIn(character, reference)

    def test_lists_do_not_sell_without_measures(self):
        self.env.ref('website_sale.products_add_to_cart').active = True  # The button of the lists is optional
        page = html.fromstring(self.url_open('/shop').text)
        for product, expected in ((self.blind, False), (self.product.product_tmpl_id, True)):
            card = page.xpath("//div[contains(concat(@class, ' '), 'oe_product ')][contains(., '%s')]" % product.name)
            self.assertTrue(card, product.name)
            self.assertEqual(bool(card[0].xpath(".//*[contains(@class, 'a-submit')]")), expected, product.name)
        self.product.product_tmpl_id.optional_product_ids = self.blind
        values = self.make_jsonrpc_request('/website_sale/product_configurator/get_values', {
            'product_template_id': self.product.product_tmpl_id.id, 'quantity': 1, 'so_date': '2030-01-01T10:00:00',
            'currency_id': None, 'ptav_ids': [],
        })
        self.assertFalse(values.get('optional_products'))

    def test_product_with_options(self):
        """The window with the optional products keeps the price of the measures."""
        self.blind.optional_product_ids = self.product.product_tmpl_id
        values = self.make_jsonrpc_request('/website_sale/product_configurator/get_values', {
            'product_template_id': self.blind.id, 'quantity': 1, 'so_date': '2030-01-01T10:00:00',
            'currency_id': None, 'ptav_ids': [], 'mtm': self._get_measures(),
        })
        self.assertEqual(values['products'][0]['price'], 100)
        self.assertEqual(len(values['optional_products']), 1)

    def test_cart_with_a_size_that_is_not_made_any_more(self):
        self._add_to_cart(self._get_measures())
        self.blind.mtm_table = {'widths': [100], 'heights': [100], 'prices': [[95]]}
        with self.assertRaisesRegex(ValidationError, "no longer made"):
            self.empty_cart._check_cart_is_ready_to_be_paid()

    def test_no_reorder(self):
        self._add_to_cart(self._get_measures())
        self.assertFalse(self.empty_cart.order_line._is_reorder_allowed())
