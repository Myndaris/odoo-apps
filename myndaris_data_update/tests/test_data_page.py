import re
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tools import format_date, mute_logger

from odoo.addons.myndaris_data_update.controllers import main

from .common import DataUpdateCommon

CREDIT = '<a href="https://myndaris.com/" target="_blank" rel="nofollow noopener">Powered by Myndaris</a>'


@tagged('post_install', '-at_install')
class TestDataPage(DataUpdateCommon, HttpCase):

    def setUp(self):
        super().setUp()
        main._wrong_links.clear()
        self.update = self._ask()
        self.link = f'/data-update/{self.update.access_token}'
        self.page = f'/data-update/check/{self.update.id}'

    def _get(self, url):
        return self.url_open(url, timeout=60)

    def _open_form(self):
        """Open the link of the email and the form, and return its hidden values."""
        self._get(self.link)
        page = self._get(f'{self.page}?edit=1').text
        return {
            name: re.search(rf'name="{name}" value="([^"]+)"', page)[1]
            for name in ('csrf_token', 'seen')}

    def _post(self, **values):
        return self.url_open(self.page, data={**self._open_form(), **values}, timeout=60)

    def test_confirm(self):
        token = self.update.access_token
        response = self._get(self.link)
        self.assertEqual(response.status_code, 200)
        # The statistics of the website read the address of the page.
        self.assertTrue(response.url.endswith(self.page))
        self.assertNotIn(token, response.text)
        for text in ("Northwind Bakery", "12 Mill Street", "3 Dock Road", "Olivia Bennett",
                     "Everything is correct", "never ask for bank accounts"):
            self.assertIn(text, response.text)
        self.assertNotIn("SECRET", response.text)
        self.assertEqual(response.headers['Cache-Control'], 'no-store')
        self.assertIn('noindex', response.headers['X-Robots-Tag'])
        self.assertEqual(self.update.state, 'opened')
        response = self._post(confirm='1')
        self.assertIn("Thank you", response.text)
        self.assertEqual(self.update.state, 'confirmed')
        self.assertIn("This link is not valid", self._get(self.link).text)

    def test_correct(self):
        response = self._post(**self._get_post(
            self.update, phone='nonsense', website='northwind.example.org'))
        self.assertIn("It has not been sent yet", response.text)
        self.assertIn('nonsense', response.text)
        self.assertIn('northwind.example.org', response.text)
        self.assertEqual(self.update.state, 'opened')
        response = self._post(**self._get_post(
            self.update, phone='+34 600 000 009', comment="<b>Closed</b> in August"))
        self.assertIn("Thank you", response.text)
        self.assertEqual(self.update.state, 'review')
        self.assertEqual(self.update.change_ids.new_text, '+34 600 000 009')
        self.assertEqual(self.update.comment, "<b>Closed</b> in August")
        self.assertEqual(self.customer.phone, '+34 600 000 001')

    def test_a_request_without_the_token_of_the_form_is_refused(self):
        self._get(self.link)
        with mute_logger('odoo.http'):
            response = self.url_open(self.page, data={'confirm': '1'}, timeout=60)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.update.state, 'opened')

    def test_page_only_opens_with_the_link(self):
        response = self._get(self.page)
        self.assertIn("This link is not valid", response.text)
        self.assertNotIn("Northwind", response.text)
        self.assertEqual(self.update.state, 'queued')

    def test_contact_corrected_in_odoo_while_the_form_is_open(self):
        post = {**self._get_post(self.update), **self._open_form()}
        self.customer.write({'phone': '+34 600 000 111', 'street': "55 Correct Street"})
        post['website'] = 'northwind.example.org'
        self.assertIn("Thank you", self.url_open(self.page, data=post, timeout=60).text)
        self.assertEqual(self.update.change_ids.field_name, 'website')

    def test_language_that_the_website_does_not_publish(self):
        self.env['res.lang']._activate_lang('es_ES')
        self.update.lang = 'es_ES'
        Lang = self.env.registry['res.lang']
        all_langs = Lang._get_frontend

        def only_english(lang):
            langs = all_langs(lang)
            return type(langs)({'en_US': langs['en_US']})

        with patch.object(Lang, '_get_frontend', only_english):
            response = self._get(self.link)
            self.assertTrue(response.url.endswith(self.page))
            # Without the translations of the module only the dates are in Spanish.
            self.assertIn(
                format_date(
                    self.env, self.update.date_expiry, lang_code='es_ES', date_format='long'),
                response.text)
            self._post(confirm='1')
        self.assertEqual(self.update.state, 'confirmed')

    def test_all_the_links_that_do_not_work_look_the_same(self):
        pages = [
            self._get(f'/data-update/{token}') for token in ('unknown', 'abc%00def', 'A' * 43)]
        self.update.date_expiry = fields.Date.today() - timedelta(days=1)
        pages.append(self._get(self.link))
        self.update.date_expiry = fields.Date.today()
        self.update.action_cancel()
        pages.append(self._get(self.link))
        archived = self._ask()
        link = f'/data-update/{archived.access_token}'
        archived.recipient_id = self.invoice_contact
        self.invoice_contact.active = False
        pages.append(self._get(link))
        self.invoice_contact.active = True
        self.customer.active = False
        pages.append(self._get(link))
        for page in pages:
            self.assertEqual(page.status_code, 200)
            self.assertIn("This link is not valid", page.text)
            self.assertNotIn("Northwind", page.text)
        contents = {
            re.search(r'<div id="wrap" class="o_myndaris_data.*?</div>', page.text, re.DOTALL)[0]
            for page in pages}
        self.assertEqual(len(contents), 1)

    def test_too_many_wrong_links(self):
        with patch.object(main, 'MAX_WRONG_HOUR', 2):
            codes = [self._get('/data-update/wrong').status_code for _number in range(4)]
            self.assertEqual(codes, [200, 200, 429, 429])
            # All the customers of an office, or behind a proxy, can have the same address.
            self.assertIn("Northwind", self._get(self.link).text)

    def test_credit_is_optional(self):
        self.assertNotIn('myndaris.com', self._get(self.link).text)
        self.company.myndaris_data_credit = True
        for url in (self.link, f'{self.page}?edit=1', '/data-update/unknown'):
            with self.subTest(url=url):
                self.assertEqual(self._get(url).text.count(CREDIT), 1)

    def test_preview_is_only_for_the_team(self):
        url = f'/data-update/preview/{self.customer.id}'
        self.assertNotIn("Northwind", self._get(url).text)
        new_test_user(self.env, login='data_stranger', password='data_stranger', groups='base.group_user')
        self.authenticate('data_stranger', 'data_stranger')
        self.assertEqual(self._get(url).status_code, 404)
        self.authenticate('data_manager', 'data_manager')
        for page in (url, f'{url}?edit=1'):
            with self.subTest(page=page):
                text = self._get(page).text
                self.assertIn("Northwind", text)
                self.assertIn("Preview", text)
        other = self.env['res.company'].create({'name': "Harbour Two", 'myndaris_ask_phone': 'hide'})
        self.user.company_ids += other
        text = self._get(f'{url}?company_id={other.id}').text
        self.assertNotIn('+34 600 000 001', text)
        self.assertIn(f'company_id={other.id}&amp;edit=1', text)
        # The team does not count as the customer, although somebody opens the link.
        self._get(self.link)
        self.assertEqual(self.update.state, 'queued')

    def test_states(self):
        states = self._get(f'/data-update/states/{self.spain.id}').json()
        self.assertIn([self.env.ref('base.state_es_m').id, "Madrid"], states)
        self.assertEqual(self._get('/data-update/states/99999999999999').json(), [])
