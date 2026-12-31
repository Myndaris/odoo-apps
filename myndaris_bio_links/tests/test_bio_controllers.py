import base64
import json
from datetime import datetime, timedelta
from unittest.mock import patch

from lxml import html

from odoo import Command
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.myndaris_bio_links.tests.common import make_image


@tagged('-at_install', 'post_install')
class TestBioControllers(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env['website'].search([], limit=1)
        cls.page = cls.env['myndaris.bio.page'].create({
            'name': "Olive & Thyme",
            'bio': "Seasonal <b>kitchen</b>",
            'website_id': cls.website.id,
            'slug': 'olive-test',
            'is_published': True,
            'button_ids': [
                Command.create({'name': "Shop", 'url': '/shop', 'is_highlighted': True}),
                Command.create({'name': "Visit us", 'kind': 'heading'}),
                Command.create({'name': "Hidden", 'url': '/hidden', 'is_visible': False}),
                Command.create({'name': "Over", 'url': '/over', 'date_end': datetime.now() - timedelta(days=1)}),
            ],
            'social_ids': [Command.create({'kind': 'social', 'url': 'https://www.instagram.com/example'})],
        })
        cls.button = cls.page.button_ids[0]

    def _get_page(self, url='/links/olive-test'):
        response = self.url_open(url)
        self.assertEqual(response.status_code, 200)
        return html.fromstring(response.content)

    def _count(self, **params):
        response = self.url_open(
            '/links/count', data=json.dumps({'jsonrpc': '2.0', 'params': params}),
            headers={'Content-Type': 'application/json'})
        return response.json().get('result')

    def test_public_page(self):
        tree = self._get_page()
        self.assertEqual(tree.xpath("//h1")[0].text_content(), "Olive & Thyme")
        self.assertEqual(tree.xpath("//p[hasclass('o_mbl_bio')]")[0].text_content(), "Seasonal <b>kitchen</b>")
        self.assertEqual(
            [link.text_content().strip() for link in tree.xpath("//a[hasclass('o_mbl_button')]")], ["Shop"])
        self.assertEqual(len(tree.xpath("//a[hasclass('o_mbl_button_highlighted')]")), 1)
        self.assertEqual(tree.xpath("//h2")[0].text_content(), "Visit us")
        social, = tree.xpath("//ul[hasclass('o_mbl_socials')]//a")
        self.assertEqual(social.get('aria-label'), "Instagram")
        self.assertFalse(tree.xpath("//*[@id='wrapwrap']"), "Without the header and footer of the website")
        self.assertEqual(tree.xpath("//body")[0].get('data-page-id'), str(self.page.id))

    def test_head_for_search_and_sharing(self):
        tree = self._get_page()
        self.assertEqual(tree.xpath("//title")[0].text, "Olive & Thyme | %s" % self.website.name)
        self.assertEqual(tree.xpath("//meta[@name='description']/@content"), ["Seasonal <b>kitchen</b>"])
        self.assertTrue(tree.xpath("//link[@rel='canonical']/@href")[0].endswith('/links/olive-test'))
        self.assertTrue(tree.xpath("//meta[@property='og:image']/@content")[0].startswith('http'))
        self.assertFalse(tree.xpath("//meta[@name='robots']"))
        self.assertIn('/links/olive-test', self.url_open('/sitemap.xml').text)

    def test_structured_data(self):
        self.page.name = "Olive </script><script>alert(1)</script>"
        script, = self._get_page().xpath("//script[@type='application/ld+json']")
        self.assertEqual(json.loads(script.text)['mainEntity']['name'], self.page.name)

    def test_no_session_cookie(self):
        """ Neither the page nor the files that it loads leave the session cookie. """
        self.page.write({'photo': base64.b64encode(make_image()), 'cover': base64.b64encode(make_image(1600, 800))})
        files = self._get_page().xpath(
            "//link[@rel='stylesheet' or @rel='icon']/@href | //script/@src | //img/@src")
        self.assertEqual(len(files), 5, "Style, icon, script, cover and photo")
        for url in ('/links/olive-test', *files):
            with self.subTest(url=url):
                self.opener.cookies.pop('session_id', None)
                response = self.url_open(url)
                self.assertEqual(response.status_code, 200)
                self.assertNotIn('session_id', response.headers.get('Set-Cookie', ''))

    def test_credit(self):
        self.assertNotIn('myndaris.com', self.url_open('/links/olive-test').text)
        self.page.show_credit = True
        credit, = self._get_page().xpath("//a[@href='https://myndaris.com/']")
        self.assertEqual(credit.text, "Powered by Myndaris")
        self.assertEqual((credit.get('rel'), credit.get('target')), ('nofollow noopener', '_blank'))

    def test_languages(self):
        self.assertFalse(self._get_page().xpath("//footer"))
        spanish = self.env['res.lang']._activate_lang('es_ES')
        self.website.language_ids += spanish
        self.page.with_context(lang='es_ES').name = "Oliva y Tomillo"
        tree = self._get_page('/es/links/olive-test')
        self.assertEqual(tree.xpath("//h1")[0].text_content(), "Oliva y Tomillo")
        self.assertEqual(tree.get('lang'), 'es-ES')
        self.assertTrue(tree.xpath("//link[@rel='canonical']/@href")[0].endswith('/es/links/olive-test'))
        self.assertEqual(len(tree.xpath("//link[@rel='alternate']")), 3, "Two languages and the default one")
        self.assertEqual(tree.xpath("//a[hasclass('o_mbl_button')]/@href"), ['/es/shop'])
        english, spanish = tree.xpath("//footer//a/@href")
        self.assertEqual(self._get_page(spanish).get('lang'), 'es-ES')
        self.assertEqual(self._get_page('/links/olive-test').get('lang'), 'es-ES', "The choice is remembered")
        self.assertEqual(self._get_page(english).get('lang'), 'en-US')

    def test_unpublished_page(self):
        self.page.is_published = False
        self.assertEqual(self.url_open('/links/olive-test').status_code, 404)
        self.assertFalse(self._count(page_id=self.page.id))
        self.assertNotIn('/links/olive-test', self.url_open('/sitemap.xml').text)
        self.assertEqual(self.url_open('/links/does-not-exist').status_code, 404)

    def test_page_of_other_website(self):
        self.page.website_id = self.env['website'].create({'name': "Other", 'domain': 'https://other.example.com'})
        self.assertEqual(self.url_open('/links/olive-test').status_code, 404)

    def test_preview(self):
        self.page.is_published = False
        url = '/links/preview/%d' % self.page.id
        self.assertIn('/web/login', self.url_open(url).url)
        new_test_user(self.env, 'bio_portal', groups='base.group_portal')
        self.authenticate('bio_portal', 'bio_portal')
        self.assertEqual(self.url_open(url).status_code, 404)
        new_test_user(self.env, 'bio_designer', groups='base.group_user,website.group_website_designer')
        self.authenticate('bio_designer', 'bio_designer')
        tree = self._get_page(url + '?style=pop&color_button=%23112233&color_highlight=red;x:y')
        body = tree.xpath("//body")[0]
        self.assertIn('o_mbl_style_pop', body.get('class'))
        self.assertIn('--o-mbl-button: #112233;', body.get('style'))
        self.assertNotIn('x:y', body.get('style'))
        self.assertIsNone(body.get('data-page-id'), "The preview is not counted")
        self.assertEqual(tree.xpath("//meta[@name='robots']/@content"), ['noindex'])

    def test_count(self):
        self.assertTrue(self._count(page_id=self.page.id))
        self.assertTrue(self._count(page_id=self.page.id, link_id=self.button.id))
        self.assertTrue(self._count(page_id=self.page.id, link_id=self.button.id))
        self.page.invalidate_recordset()
        self.assertEqual((self.page.view_count, self.page.click_count), (1, 2))

    def test_count_rejects_wrong_data(self):
        other = self.env['myndaris.bio.page'].create({'name': "Other", 'is_published': True})
        heading = self.page.button_ids.filtered(lambda link: link.kind == 'heading')
        for params in (
            {}, {'page_id': 0}, {'page_id': str(self.page.id)}, {'page_id': [self.page.id]}, {'page_id': 2 ** 40},
            {'page_id': self.page.id, 'link_id': other.button_ids[0].id},
            {'page_id': self.page.id, 'link_id': heading.id},
            {'page_id': self.page.id, 'link_id': 0},
            {'page_id': self.page.id, 'link_id': 2 ** 40},
            {'page_id': self.page.id, 'link_id': {'id': 1}},
        ):
            with self.subTest(params=params):
                self.assertFalse(self._count(**params))
        self.assertFalse(self.env['myndaris.bio.stat'].search([('page_id', '=', self.page.id)]))

    def test_team_is_not_counted(self):
        new_test_user(self.env, 'bio_employee', groups='base.group_user')
        self.authenticate('bio_employee', 'bio_employee')
        self.assertIsNone(self._get_page().xpath("//body")[0].get('data-page-id'))
        self.assertFalse(self._count(page_id=self.page.id))

    def test_images(self):
        url = '/links/image/%d/%s?v=1'
        self.assertEqual(self.url_open(url % (self.page.id, 'photo')).status_code, 404)
        self.page.write({'photo': base64.b64encode(make_image()), 'cover': base64.b64encode(make_image(1600, 800))})
        response = self.url_open(url % (self.page.id, 'photo'))
        self.assertEqual((response.status_code, response.headers['Content-Type']), (200, 'image/png'))
        self.assertIn('immutable', response.headers['Cache-Control'])
        self.assertEqual(self.url_open(url % (self.page.id, 'share')).status_code, 200)
        tree = self._get_page()
        self.assertEqual(tree.xpath("//meta[@property='og:image:width']/@content"), ['1200'])
        self.assertEqual(self.url_open(url % (self.page.id, 'qr_code')).status_code, 404)
        self.assertEqual(self.url_open(url % (2 ** 40, 'photo')).status_code, 404)
        self.page.is_published = False
        self.assertEqual(self.url_open(url % (self.page.id, 'photo')).status_code, 404)

    def test_images_are_not_read_to_show_the_page(self):
        self.page.write({'photo': base64.b64encode(make_image()), 'cover': base64.b64encode(make_image(1600, 800))})
        with patch.object(self.env.registry['ir.attachment'], '_file_read') as file_read:
            tree = self._get_page()
        self.assertEqual(len(tree.xpath("//img")), 2)
        file_read.assert_not_called()
