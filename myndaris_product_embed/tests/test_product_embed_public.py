import json
from urllib.parse import quote

from lxml import html

from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.myndaris_product_embed.tests.common import ProductEmbedCase


@tagged('-at_install', 'post_install')
class TestProductEmbedPublic(ProductEmbedCase, HttpCase):
    _test_user_groups = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._create_shop()
        cls.url = f'/product-embed/{cls.embed.key}'

    def _get_page(self, url=None):
        response = self.url_open(url or self.url)
        self.assertEqual(response.status_code, 200)
        return html.fromstring(response.content)

    def _visit(self, product, embed=None, **kwargs):
        return self.url_open(
            f'/product-embed/{(embed or self.embed).key}/{product.id}', allow_redirects=False, **kwargs)

    def _get_visits(self):
        return self.env['myndaris.product.embed.stat'].search([('embed_id', '=', self.embed.id)])

    def test_page(self):
        tree = self._get_page()
        self.assertEqual(tree.xpath("//h2")[0].text_content(), "Reed Lamp")
        self.assertIn("40.00", tree.xpath("//p[hasclass('o_mpe_price')]")[0].text_content())
        button, = tree.xpath("//a[hasclass('o_mpe_button')]")
        self.assertIn("View product", button.text_content())
        self.assertEqual(button.get('href'), f'{self.url}/{self.lamp.id}')
        self.assertEqual(button.get('target'), '_blank')
        self.assertIn(self.website.name, tree.xpath("//footer")[0].text_content())
        self.assertFalse(tree.xpath("//*[@id='wrapwrap']"), "Without the header and footer of the website")

    def test_own_texts_and_colors(self):
        self.embed.write({
            'button_text': "Buy <b>now</b>", 'color_button': '#112233', 'layout': 'horizontal',
            'show_shop_name': False})
        tree = self._get_page()
        self.assertIn("Buy <b>now</b>", tree.xpath("//a[hasclass('o_mpe_button')]")[0].text_content())
        self.assertIn('--o-mpe-button: #112233;', tree.xpath("//body")[0].get('style'))
        self.assertTrue(tree.xpath("//main[hasclass('o_mpe_layout_horizontal')]"))
        self.assertFalse(tree.xpath("//footer"))

    def test_headers(self):
        response = self.url_open(self.url)
        self.assertEqual(response.headers['Content-Security-Policy'], 'frame-ancestors *')
        self.assertNotIn('X-Frame-Options', response.headers)
        self.assertEqual(response.headers['Cache-Control'], 'public, max-age=300')
        self.assertIn('noindex', response.headers['X-Robots-Tag'])
        self.assertNotIn('Set-Cookie', response.headers)
        self.embed.allowed_domains = "garden-blog.com"
        policy = self.url_open(self.url).headers['Content-Security-Policy']
        self.assertEqual(policy, "frame-ancestors 'self' http://garden-blog.com http://*.garden-blog.com")

    def test_session_is_not_used(self):
        """ Somebody signed in to the shop gets the same answer as everybody else. """
        anonymous = self.url_open(self.url).text
        self._set_feature('product.group_product_pricelist', True)
        self._create_pricelist("Public", 0.0, sequence=-10, selectable=True, website_id=self.website.id)
        user = new_test_user(self.env, 'embed_customer', groups='base.group_portal')
        user.partner_id.property_product_pricelist = self._create_pricelist("Resellers", 50.0, selectable=False)
        self.authenticate('embed_customer', 'embed_customer')
        response = self.url_open(self.url)
        self.assertEqual(response.text, anonymous)
        self.assertNotIn('Set-Cookie', response.headers)

    def test_campaign_in_the_address(self):
        """ Odoo saves its marketing cookies with these parameters: the cards do not let it. """
        for url in (self.url, f'{self.url}/{self.lamp.id}'):
            response = self.url_open(f'{url}?utm_source=x&utm_medium=y&utm_campaign=z', allow_redirects=False)
            self.assertNotIn('Set-Cookie', response.headers)

    def test_hidden_zero_price(self):
        self.lamp.list_price = 0.0
        self._hide_zero_prices()
        self.assertFalse(self._get_page().xpath("//p[hasclass('o_mpe_price')]"))

    def test_credit(self):
        self.assertNotIn('myndaris.com', self.url_open(self.url).text)
        self.embed.show_credit = True
        credit, = self._get_page().xpath("//a[@href='https://myndaris.com/']")
        self.assertEqual(credit.text_content(), "Powered by Myndaris")
        self.assertEqual((credit.get('rel'), credit.get('target')), ('nofollow noopener', '_blank'))

    def test_nothing_to_show(self):
        self.lamp.is_published = False
        tree = self._get_page()
        self.assertFalse(tree.xpath("//li"))
        self.assertTrue(tree.xpath("//p[hasclass('o_mpe_empty')]//a")[0].get('href').endswith('/shop'))
        self.assertNotIn("Reed Lamp", tree.text_content())

    def test_unknown(self):
        self.assertEqual(self.url_open('/product-embed/0123456789ab').status_code, 404)

    def test_archived(self):
        """ The other websites show a message with the link of the shop, not an error page. """
        self.embed.write({'active': False, 'allowed_domains': "garden-blog.com"})
        response = self.url_open(self.url)
        self.assertEqual(response.status_code, 404)
        self.assertIn('garden-blog.com', response.headers['Content-Security-Policy'])
        tree = html.fromstring(response.content)
        self.assertFalse(tree.xpath("//li"))
        self.assertTrue(tree.xpath("//main//p[hasclass('o_mpe_empty')]//a"))
        self.assertTrue(self._visit(self.lamp).headers['Location'].endswith('/shop'))
        self.assertFalse(self._get_visits())

    def test_language(self):
        spanish = self.env['res.lang']._activate_lang('es_ES')
        self.website.language_ids += spanish
        self.lamp.with_context(lang='es_ES').name = "Lámpara de junco"
        self.assertEqual(self._get_page().xpath("//h2")[0].text_content(), "Reed Lamp")
        self.embed.lang_id = spanish
        tree = self._get_page()
        self.assertEqual(tree.xpath("//h2")[0].text_content(), "Lámpara de junco")
        self.assertEqual(tree.get('lang'), 'es-ES')

    def test_visits(self):
        self.embed.reference = 'garden-blog'
        response = self._visit(self.lamp)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers['Location'].endswith(f'{self.lamp.website_url}?ref=garden-blog'))
        self.assertEqual(response.headers['Cache-Control'], 'no-store')
        self.assertNotIn('Set-Cookie', response.headers)
        self._visit(self.lamp)
        stat = self._get_visits()
        self.assertEqual((stat.total, stat.reference, stat.product_tmpl_id), (2, 'garden-blog', self.lamp))
        self.assertEqual(self.embed.visit_count, 2)
        self.embed.reference = 'press'
        self._visit(self.lamp)
        self.assertEqual(len(self._get_visits()), 2, "The earlier visits keep their reference")

    def test_visits_not_counted(self):
        self._visit(self.lamp, headers={'User-Agent': 'Googlebot/2.1'})
        self._visit(self.lamp, method='HEAD')
        for product in (self.vase, self.draft):
            response = self._visit(product)
            self.assertTrue(response.headers['Location'].endswith('/shop'), "It is not in this embed")
        self.assertEqual(self.url_open(f'{self.url}/99999999999').status_code, 404)
        self.assertFalse(self._get_visits())

    def test_preview(self):
        values = {
            'website_id': self.website.id, 'source': 'products', 'product_ids': (self.lamp + self.draft).ids,
            'layout': 'grid', 'color_button': '#112233', 'show_price': True, 'key': 'x',
        }
        url = '/product-embed/preview?values=' + quote(json.dumps(values))
        self.assertIn('/web/login', self.url_open(url).url)
        new_test_user(self.env, 'embed_employee', groups='base.group_user')
        self.authenticate('embed_employee', 'embed_employee')
        self.assertEqual(self.url_open(url).status_code, 404)
        new_test_user(self.env, 'embed_designer', groups='base.group_user,website.group_website_designer')
        self.authenticate('embed_designer', 'embed_designer')
        response = self.url_open(url)
        self.assertEqual(response.headers['Content-Security-Policy'], "frame-ancestors 'self'")
        tree = html.fromstring(response.content)
        self.assertEqual([name.text_content() for name in tree.xpath("//h2")], ["Reed Lamp"])
        self.assertTrue(tree.xpath("//main[hasclass('o_mpe_layout_grid')]"))
        self.assertTrue(tree.xpath("//a[hasclass('o_mpe_button')]")[0].get('href').endswith(self.lamp.website_url))
        for wrong in ('[1', '["website_id"]', '{"website_id": false}', '{"website_id": 987654}'):
            with self.subTest(wrong=wrong):
                self.assertEqual(self.url_open('/product-embed/preview?values=' + quote(wrong)).status_code, 404)
