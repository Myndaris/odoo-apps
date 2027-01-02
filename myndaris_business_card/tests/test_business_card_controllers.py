import json

from lxml import html

from odoo import Command
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.myndaris_business_card.tests.common import BusinessCardCommon, make_image


@tagged('-at_install', 'post_install')
class TestBusinessCardControllers(BusinessCardCommon, HttpCase):

    def _get(self, url='/card/ana-garcia-lopez'):
        response = self.url_open(url, timeout=60)
        self.assertEqual(response.status_code, 200)
        return html.fromstring(response.content)

    def _get_status(self, url):
        return self.url_open(url, timeout=60, allow_redirects=False).status_code

    def _count(self, **params):
        response = self.url_open(
            '/card/count', data=json.dumps({'jsonrpc': '2.0', 'params': params}),
            headers={'Content-Type': 'application/json'}, timeout=60)
        return response.json().get('result')

    def test_public_card(self):
        self.card.write({
            'name': "Ana <b>García</b>", 'show_whatsapp': True,
            'link_ids': [
                Command.create({'url': "@ana", 'network': 'linkedin'}),
                Command.create({'url': "www.example.com/meet", 'network': 'calendar'}),
            ]})
        tree = self._get()
        self.assertEqual(tree.xpath("//h1")[0].text_content(), "Ana <b>García</b>")
        self.assertEqual(
            tree.xpath("//ul[hasclass('o_mbc_actions')]//a/@href")[:3],
            ['tel:+34600000000', 'https://wa.me/34600000000', 'mailto:ana@example.com'])
        self.assertIn('Calle+Mayor+1', tree.xpath("//ul[hasclass('o_mbc_actions')]//a/@href")[3])
        self.assertEqual(tree.xpath("//ul[hasclass('o_mbc_socials')]//a/@aria-label"), ["LinkedIn"])
        self.assertEqual(tree.xpath("//a[hasclass('o_mbc_link')]")[0].text_content().strip(), "Book a meeting")
        self.assertEqual(tree.xpath("//a[hasclass('o_mbc_save')]/@href"), ['/card/ana-garcia-lopez/contact.vcf'])
        self.assertFalse(tree.xpath("//*[@id='wrapwrap']"), "Without the header and footer of the website")
        self.assertEqual(tree.xpath("//body")[0].get('data-card-id'), str(self.card.id))

    def test_hidden_from_search_engines_by_default(self):
        for url in ('/card/ana-garcia-lopez', '/card/ana-garcia-lopez/contact.vcf'):
            self.assertEqual(self.url_open(url, timeout=60).headers.get('X-Robots-Tag'), 'noindex')
        self.assertEqual(self._get().xpath("//meta[@name='robots']/@content"), ['noindex'])
        self.assertNotIn('/card/', self.url_open('/sitemap.xml', timeout=60).text)

    def test_shown_in_search_engines(self):
        self.card.is_indexed = True
        response = self.url_open('/card/ana-garcia-lopez', timeout=60)
        self.assertNotIn('X-Robots-Tag', response.headers)
        self.assertNotIn('noindex', response.text)
        self.assertIn('/card/ana-garcia-lopez', self.url_open('/sitemap.xml', timeout=60).text)

    def test_contact_file(self):
        response = self.url_open('/card/ana-garcia-lopez/contact.vcf', timeout=60)
        self.assertEqual(response.headers['Content-Type'], 'text/vcard; charset=utf-8')
        self.assertEqual(response.headers['Content-Disposition'], 'inline; filename="ana-garcia-lopez.vcf"')
        self.assertIn("FN:Ana García López\r\n", response.content.decode())

    def test_other_files(self):
        self.assertEqual(self._get_status('/card/ana-garcia-lopez/photo'), 404, "There is no photo")
        self.card.photo = make_image()
        self.env.flush_all()
        for name, mimetype in (('photo', 'image/png'), ('qr.svg', 'image/svg+xml'), ('qr.png', 'image/png')):
            with self.subTest(name=name):
                response = self.url_open(f'/card/ana-garcia-lopez/{name}', timeout=60)
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.headers['Content-Type'].startswith(mimetype))
        self.assertEqual(self._get_status('/card/ana-garcia-lopez/user_id'), 404)
        self.assertEqual(len(self._get().xpath("//img[hasclass('o_mbc_photo')]")), 1)

    def test_no_session_cookie(self):
        self.card.photo = make_image()
        files = self._get().xpath("//link[@rel='stylesheet' or @rel='icon']/@href | //script/@src | //img/@src")
        self.assertGreaterEqual(len(files), 5)
        for url in ('/card/ana-garcia-lopez', '/card/ana-garcia-lopez/contact.vcf', *files):
            with self.subTest(url=url):
                self.opener.cookies.pop('session_id', None)
                response = self.url_open(url, timeout=60)
                self.assertEqual(response.status_code, 200)
                self.assertNotIn('session_id', response.headers.get('Set-Cookie', ''))

    def test_drafts_and_other_websites_are_not_shown(self):
        self.assertEqual(self._get_status('/card/does-not-exist'), 404)
        self.card.state = 'draft'
        for path in ('', '/contact.vcf', '/photo', '/logo', '/qr.svg'):
            self.assertEqual(self._get_status(f'/card/ana-garcia-lopez{path}'), 404)
        self.card.write({
            'state': 'published',
            'website_id': self.env['website'].create({'name': "Other", 'domain': 'https://other.example.com'}).id})
        self.assertEqual(self._get_status('/card/ana-garcia-lopez'), 404)

    def test_switched_off_card(self):
        self.card.photo = make_image()
        colleague = self.Card.create({'name': "Luis Pérez", 'state': 'published'})
        self.card.write({'state': 'off', 'replacement_id': colleague.id, 'is_indexed': True})
        tree = self._get()
        text = tree.text_content()
        self.assertNotIn("Ana García", text)
        self.assertNotIn("ana@example.com", html.tostring(tree).decode())
        self.assertEqual(tree.xpath("//h1")[0].text_content(), self.company.name)
        self.assertEqual(tree.xpath("//a[hasclass('o_mbc_replacement')]/@href"), ['/card/luis-perez'])
        self.assertIn('tel:+34600000001', tree.xpath("//ul[hasclass('o_mbc_actions')]//a/@href"))
        self.assertEqual(tree.xpath("//meta[@name='robots']/@content"), ['noindex'])
        self.assertIsNone(tree.xpath("//body")[0].get('data-card-id'))
        self.assertEqual(self._get_status('/card/ana-garcia-lopez/photo'), 404)
        self.assertEqual(self._get_status('/card/ana-garcia-lopez/contact.vcf'), 303)
        self.assertNotIn('/card/ana-garcia-lopez', self.url_open('/sitemap.xml', timeout=60).text)
        colleague.state = 'off'
        self.website.myndaris_card_off_message = "We have moved"
        tree = self._get()
        self.assertFalse(tree.xpath("//a[hasclass('o_mbc_replacement')]"))
        self.assertIn("We have moved", tree.text_content())

    def test_switched_off_card_of_a_company_without_phone(self):
        self.company.partner_id.write({'phone': False, 'email': False})
        self.card.state = 'off'
        text = self._get().text_content()
        self.assertIn("Visit our website to contact us", text)
        self.assertNotIn("call us", text)

    def test_card_of_an_archived_person(self):
        """ The card is hidden at once, without waiting for the daily task. """
        self.employee.active = False
        self.assertEqual(self._get().xpath("//h1")[0].text_content(), self.company.name)

    def test_credit(self):
        self.assertNotIn('myndaris.com', self.url_open('/card/ana-garcia-lopez', timeout=60).text)
        self.website.myndaris_card_credit = True
        credit, = self._get().xpath("//a[@href='https://myndaris.com/']")
        self.assertEqual(credit.text, "Powered by Myndaris")
        self.assertEqual((credit.get('rel'), credit.get('target')), ('nofollow noopener', '_blank'))

    def test_languages(self):
        self.assertFalse(self._get().xpath("//footer"))
        self.website.language_ids += self.env['res.lang']._activate_lang('es_ES')
        self.card.with_context(lang='es_ES').job_title = "Jefa de ventas"
        tree = self._get('/es/card/ana-garcia-lopez')
        self.assertEqual(tree.get('lang'), 'es-ES')
        self.assertEqual(tree.xpath("//p[hasclass('o_mbc_job')]")[0].text_content(), "Jefa de ventas")
        self.assertEqual(len(tree.xpath("//link[@rel='alternate']")), 3, "Two languages and the default one")
        contact_url, = tree.xpath("//a[hasclass('o_mbc_save')]/@href")
        self.assertIn("TITLE:Jefa de ventas", self.url_open(contact_url, timeout=60).content.decode())
        self.assertEqual(len(tree.xpath("//footer//a")), 2)

    def test_preview(self):
        self.card.state = 'draft'
        url = f'/card/preview/{self.card.id}'
        self.assertIn('/web/login', self.url_open(url, timeout=60).url)
        new_test_user(self.env, 'card_other', groups='base.group_user')
        self.authenticate('card_other', 'card_other')
        self.assertEqual(self._get_status(url), 404)
        self.assertEqual(self._get_status(f'{url}/contact.vcf'), 404)
        self.authenticate('card_manager', 'card_manager')
        tree = self._get(url + '?own_design=1&design=night&color=%23112233&color_accent=red;x:y')
        body = tree.xpath("//body")[0]
        self.assertIn('o_mbc_night', body.get('class'))
        self.assertIn('--o-mbc-brand: #112233;', body.get('style'))
        self.assertNotIn('x:y', body.get('style'))
        self.assertIsNone(body.get('data-card-id'), "The preview is not counted")
        self.assertEqual(tree.xpath("//a[hasclass('o_mbc_save')]/@href"), [f'{url}/contact.vcf'])
        response = self.url_open(f'{url}/qr.svg?download=1', timeout=60)
        self.assertEqual(response.headers['Content-Disposition'], 'attachment; filename="ana-garcia-lopez-qr.svg"')

    def test_count(self):
        self.assertTrue(self._count(card_id=self.card.id, kind='view'))
        self.assertTrue(self._count(card_id=self.card.id, kind='view'))
        self.assertTrue(self._count(card_id=self.card.id, kind='save'))
        self.card.invalidate_recordset()
        self.assertEqual((self.card.view_count, self.card.save_count), (2, 1))

    def test_count_rejects_wrong_data(self):
        for params in (
            {}, {'card_id': self.card.id}, {'card_id': self.card.id, 'kind': 'x'}, {'card_id': str(self.card.id), 'kind': 'view'},
            {'card_id': 0, 'kind': 'view'}, {'card_id': 2 ** 40, 'kind': 'view'}, {'card_id': [1], 'kind': 'view'},
        ):
            with self.subTest(params=params):
                self.assertFalse(self._count(**params))
        self.card.state = 'off'
        self._count(card_id=self.card.id, kind='view')
        self.authenticate('card_manager', 'card_manager')
        self.card.state = 'published'
        self.assertFalse(self._count(card_id=self.card.id, kind='view'), "The team is not counted")
        self.assertFalse(self.env['myndaris.business.card.stat'].search([('card_id', '=', self.card.id)]))
