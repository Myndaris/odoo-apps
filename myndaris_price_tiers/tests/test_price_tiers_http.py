from lxml import html

from odoo.fields import Command
from odoo.tests import HttpCase, JsonRpcException, mute_logger, tagged
from odoo.tools import html2plaintext

from odoo.addons.myndaris_price_tiers.tests.common import PriceTiersCommon


@tagged('post_install', '-at_install')
class TestPriceTiersHttp(PriceTiersCommon, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._create_rule(10, price=8.0)
        cls._create_rule(50, price=6.0)

    def setUp(self):
        super().setUp()
        self.authenticate(None, None)

    def _get_box(self, template=None):
        """Return the element with the quantity prices of a product page."""
        response = self.url_open((template or self.template).website_url)
        self.assertEqual(response.status_code, 200)
        boxes = html.fromstring(response.content).xpath("//div[contains(@class, 'o_myndaris_pt ')]")
        self.assertLessEqual(len(boxes), 1)
        return boxes[0] if boxes else None

    def _get_combination_info(self, product=None, template=None, **kwargs):
        product = product or self.product
        return self.make_jsonrpc_request('/website_sale/get_combination_info', {
            'product_template_id': (template or product.product_tmpl_id).id,
            'product_id': product.id,
            'combination': product.product_template_attribute_value_ids.ids,
            'add_qty': 1,
            **kwargs,
        })

    def test_product_page(self):
        """An anonymous visitor reads a table with header cells."""
        box = self._get_box()
        [table] = box.xpath('.//table')
        rows = table.xpath('.//tbody/tr')
        self.assertEqual([row.get('data-pt-min') for row in rows], ['1', '10', '50'])
        self.assertEqual([row.get('data-pt-max') for row in rows], ['9', '49', None])
        self.assertEqual(
            [' '.join(row.text_content().split()) for row in table.xpath('.//thead/tr/th')],
            ["Quantity", "Unit price", "You save"])
        self.assertEqual(len(table.xpath(".//tbody/tr/th[@scope='row']//button")), 3)
        self.assertIn("8.00", rows[1].text_content())
        self.assertIn("20%", rows[1].text_content())
        self.assertRegex(
            box.xpath(".//p[@role='status']")[0].text, r"^Add 9 more and pay \D*8\.00\D* each\.$")

    def test_layouts_and_positions(self):
        for layout, tag in (('table', 'tr'), ('cards', 'li'), ('line', 'li')):
            for position in ('price', 'before_cart', 'after_cart'):
                with self.subTest(layout=layout, position=position):
                    self.website.write({
                        'myndaris_pt_layout': layout,
                        'myndaris_pt_position': position,
                        'myndaris_pt_show_total': True,
                        'myndaris_pt_title': "Buy more, pay less",
                    })
                    box = self._get_box()
                    [tier] = box.xpath(f".//{tag}[@data-pt-min='50']")
                    text = ' '.join(tier.text_content().split())
                    for value in ("50+", "6.00", "40%", "300.00", "for 50"):
                        self.assertIn(value, text)
                    self.assertIn("Buy more, pay less", box.text_content())
                    # Inside the element where the interactions of the shop look for it.
                    self.assertTrue(box.xpath("ancestor::*[contains(@class, 'js_product')]"))

    def test_hidden_columns(self):
        self.website.write({'myndaris_pt_show_price': False, 'myndaris_pt_show_message': False})
        box = self._get_box()
        self.assertEqual(len(box.xpath('.//thead/tr/th')), 2)
        self.assertNotIn("8.00", box.text_content())
        self.assertFalse(box.xpath(".//p[@role='status']"))
        # Something has to be shown.
        self.website.myndaris_pt_show_saving = False
        self.assertIn("8.00", self._get_box().text_content())

    def test_without_quantity_box(self):
        """The quantities are not buttons if the visitor cannot choose one."""
        view = self.env.ref('website_sale.product_quantity')
        view.with_context(website_id=self.website.id).active = False
        box = self._get_box()
        self.assertEqual(len(box.xpath('.//tbody/tr')), 3)
        self.assertFalse(box.xpath('.//button'))
        self.assertFalse(box.xpath(".//p[@role='status']"))

    def test_hidden_product(self):
        self.template.myndaris_pt_hidden = True
        self.assertIsNone(self._get_box())

    def test_products_not_sold_online(self):
        """The shop can show the price of some categories without the button to buy them."""
        category = self.env['product.public.category'].create({
            'name': "On request",
            'product_tmpl_ids': [Command.link(self.template.id)],
        })
        self.website.write({
            'myndaris_pt_in_shop': True,
            'prevent_sale': True,
            'prevent_sale_for': 'specific_categories',
            'prevent_sale_for_categories': [Command.link(category.id)],
        })
        self.assertTrue(self._get_combination_info()['prevent_sale'])
        self.assertEqual(self._get_box().text_content().strip(), '')
        self.assertEqual(
            self._get_combination_info(myndaris_price_tiers=True)['myndaris_price_tiers'], '')
        self.assertNotIn("(50+)", self.url_open('/shop?search=Test notebook').text)

        self.website.prevent_sale = False
        self.assertIn("8.00", self._get_box().text_content())
        self.assertIn("(50+)", self.url_open('/shop?search=Test notebook').text)

    def test_change_of_variant(self):
        """The prices change with the variant, also when one of them has no quantity prices."""
        template = self._create_template_with_sizes()
        small, large = template.product_variant_ids
        self._create_rule(5, price=4.0, product_tmpl_id=template.id, product_id=large.id)
        # The place is there although the first variant has nothing to show.
        box = self._get_box(template)
        self.assertEqual(box.text_content().strip(), '')

        self.assertEqual(
            self._get_combination_info(small, myndaris_price_tiers=True)['myndaris_price_tiers'], '')
        info = self._get_combination_info(large, myndaris_price_tiers=True)
        self.assertIn("4.00", info['myndaris_price_tiers'])
        # Other pages do not ask for them.
        self.assertNotIn('myndaris_price_tiers', self._get_combination_info(large))

    def test_impossible_combination(self):
        template = self._create_template_with_sizes()
        small, large = self._get_sizes(template)
        self._create_rule(5, price=4.0, product_tmpl_id=template.id)
        product = template.product_variant_ids[0]
        info = self._get_combination_info(
            product, combination=(small + large).ids, myndaris_price_tiers=True)
        self.assertFalse(info['is_combination_possible'])
        self.assertEqual(info['myndaris_price_tiers'], '')

    def test_unpublished_product(self):
        self.template.website_published = False
        with mute_logger('odoo.http'), self.assertRaises(JsonRpcException):
            self._get_combination_info(myndaris_price_tiers=True)

    def test_prices_of_other_customers(self):
        """Each visitor only receives the prices of their own pricelist."""
        pricelist = self._create_pricelist(name="Wholesale", website_id=self.website.id)
        self._create_rule(3, price=2.22, pricelist_id=pricelist.id)
        user = self._create_new_portal_user()
        user.partner_id.property_product_pricelist = pricelist

        self.assertNotIn("2.22", self._get_box().text_content())
        self.authenticate('portal_user', 'portal_user')
        box = self._get_box()
        self.assertIn("2.22", box.text_content())
        self.assertNotIn("6.00", box.text_content())
        self.authenticate(None, None)
        self.assertNotIn("2.22", self._get_box().text_content())
        self.assertNotIn(
            "2.22", self._get_combination_info(myndaris_price_tiers=True)['myndaris_price_tiers'])

    def test_cart_and_shop(self):
        self.website.write({'myndaris_pt_in_cart': True, 'myndaris_pt_in_shop': True})
        response = self.url_open('/shop?search=Test notebook')
        self.assertRegex(html2plaintext(response.text), r"From \D*6\.00\D* \(50\+\)")

        self.make_jsonrpc_request('/shop/cart/add', {
            'product_template_id': self.template.id,
            'product_id': self.product.id,
            'quantity': 7,
        })
        text = html2plaintext(self.url_open('/shop/cart').text)
        self.assertRegex(text, r"Add 3 more and pay \D*8\.00\D* each\.")

        # The page also works if a seller leaves the line without units.
        line = self.env['sale.order.line'].search(
            [('product_id', '=', self.product.id)], order='id desc', limit=1)
        line.product_uom_qty = 0
        response = self.url_open('/shop/cart')
        self.assertEqual(response.status_code, 200)
        self.assertIn("Test notebook", response.text)
        self.assertNotIn("more and pay", response.text)
