from datetime import timedelta

from lxml import html

from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.myndaris_guest_register.tests.common import GuestRegisterCommon, make_signature_url


@tagged('post_install', '-at_install')
class TestGuestForm(HttpCase, GuestRegisterCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.url = f'/guest-register/{cls.stay.access_token}'

    def _get_page(self, path=''):
        response = self.url_open(self.url + path)
        self.assertEqual(response.status_code, 200)
        return response

    def _post(self, path, page_path='', **data):
        """Send a form with the token of the page where it is."""
        page = html.fromstring(self._get_page(page_path).content)
        token = page.xpath("//input[@name='csrf_token']/@value")[0]
        return self.url_open(self.url + path, data={'csrf_token': token, **data})

    def _get_adult_post(self, **values):
        data = {**self._get_adult(), 'birth_date': '1985-04-12', **values}
        return {name: value for name, value in data.items() if value}

    def test_whole_form(self):
        self.assertIn("Olive Tree House", self._get_page().text)
        response = self._post('/traveller', '/traveller', **self._get_adult_post())
        traveller = self.stay.traveller_ids
        self.assertEqual(traveller.name, "Anna Martin Lopez")
        self.assertTrue(response.url.endswith(f'/traveller/{traveller.id}/sign'))
        sign_path = f'/traveller/{traveller.id}/sign'
        response = self._post(sign_path, sign_path, signature=make_signature_url())
        self.assertEqual(traveller.signature_state, 'signed')
        self.assertTrue(traveller.signed_at)

        # Two travellers were expected: the guest has to confirm that nobody else is coming.
        response = self._post('/send')
        self.assertIn('role="alert"', response.text)
        self.assertEqual(self.stay.state, 'waiting')
        self.guest_property.guest_message = "Ring the bell"
        response = self._post('/send', fewer='1')
        self.assertEqual(self.stay.state, 'review')
        self.assertIn("Ring the bell", response.text)
        self.assertNotIn("Martin", response.text, "The page no longer shows the data")
        # The responsible knows it, without any personal data.
        message = self.env['mail.message'].sudo().search([
            ('model', '=', self.stay._name), ('res_id', '=', self.stay.id),
            ('message_type', '=', 'user_notification')])
        self.assertEqual(message.partner_ids, self.manager.partner_id)
        self.assertNotIn("Anna", f"{message.subject} {message.body}")

        # The form is closed.
        response = self.url_open(f'{self.url}/traveller/{traveller.id}')
        self.assertTrue(response.url.endswith(self.url))
        self.assertNotIn("12345678Z", response.text)

    def test_errors_and_edit(self):
        response = self._post('/traveller', '/traveller', **self._get_adult_post(
            document_number="12345678A", surname1="", email="nothing"))
        page = html.fromstring(response.content)
        self.assertEqual(
            set(page.xpath("//*[@aria-invalid]/@name")), {'document_number', 'surname1', 'email'})
        for field in page.xpath("//*[@aria-invalid]"):
            for description in field.get('aria-describedby').split():
                self.assertEqual(len(page.xpath(f"//*[@id='{description}']")), 1)
        self.assertEqual(page.xpath("//input[@name='email']/@value"), ["nothing"])
        self.assertFalse(self.stay.traveller_ids)

        traveller = self._add_traveller()
        self._sign(traveller)
        path = f'/traveller/{traveller.id}'
        self._post(path, path, **self._get_adult_post())
        self.assertTrue(traveller.signature, "Nothing has changed")
        self._post(path, path, **self._get_adult_post(first_name="Marta"))
        self.assertEqual(traveller.first_name, "Marta")
        self.assertFalse(traveller.signature, "The signature was for other data")

    def test_child(self):
        adult = self._add_traveller(signed_on_paper=True)
        birth_date = self.stay.checkin.date() - timedelta(days=365 * 5)
        page = html.fromstring(self._get_page('/traveller').content)
        self.assertEqual(page.xpath("//input[@name='street']/@value"), ["Calle Mayor 1"])
        response = self._post('/traveller', '/traveller', **self._get_adult_post(
            first_name="Leo", birth_date=str(birth_date), document_type='none', relationship='child',
            guardian_id=str(adult.id)))
        child = self.stay.traveller_ids - adult
        self.assertEqual(child.guardian_id, adult)
        self.assertFalse(child.document_number, "Data that does not apply is not kept")
        self.assertTrue(response.url.endswith(self.url), "Children do not sign")

    def test_other_stays_are_not_reachable(self):
        other_stay = self.stay.copy()
        traveller = self._add_traveller(other_stay)
        for path in (f'/traveller/{traveller.id}', f'/traveller/{traveller.id}/sign'):
            response = self.url_open(self.url + path)
            self.assertTrue(response.url.endswith(self.url))
            self.assertNotIn("Anna", response.text)
        self._post(f'/traveller/{traveller.id}/remove', '/traveller')
        self.assertTrue(traveller.exists())
        self._post(f'/traveller/{traveller.id}', '/traveller', **self._get_adult_post(first_name="Hacked"))
        self.assertEqual(traveller.first_name, "Anna")

    def test_invalid_links(self):
        for url in ('/guest-register/x', f'/guest-register/{"x" * 43}', f'{self.url}x'):
            with self.subTest(url=url):
                self.assertEqual(self.url_open(url).status_code, 404)
        self.stay.link_expires_at = self.now - timedelta(minutes=1)
        response = self.url_open(self.url)
        self.assertEqual(response.status_code, 404)
        self.assertNotIn("Olive Tree House", response.text)
        self.stay.link_expires_at = self.now + timedelta(days=1)
        self.assertEqual(self.url_open(self.url).status_code, 200)
        self.stay.action_cancel()
        self.assertEqual(self.url_open(self.url).status_code, 404)

    def test_private_page(self):
        """No search engine, cache or third party may get the address of the page."""
        self.env['website'].search([]).google_analytics_key = 'G-TEST'
        response = self._get_page()
        self.assertEqual(response.headers['Cache-Control'], 'no-store')
        self.assertEqual(response.headers['Referrer-Policy'], 'no-referrer')
        self.assertIn('noindex', response.headers['X-Robots-Tag'])
        self.assertNotIn('googletagmanager', response.text)

    def test_own_styles(self):
        """The styles of the website would load the fonts from Google."""
        response = self._get_page()
        self.assertNotIn('googleapis', response.text)
        styles = html.fromstring(response.content).xpath("//link[@rel='stylesheet']/@href")
        css = "".join(self.url_open(url, timeout=120).text for url in styles)
        self.assertIn('.o_guest_card', css)
        self.assertIn('.form-control', css)
        self.assertNotIn('googleapis', css)

    def test_change_language(self):
        """The guest can choose another language and come back to the main one."""
        english = self.env.ref('base.lang_en')
        french = self.env['res.lang']._activate_lang('fr_FR')
        websites = self.env['website'].search([])
        websites.language_ids = english + french
        websites.default_lang_id = english

        page = html.fromstring(self.url_open(f'/{french.url_code}{self.url}').content)
        self.assertEqual(page.get('lang'), 'fr-FR')
        response = self.url_open(page.xpath("//header//a[@lang='en-US']/@href")[0])
        self.assertEqual(html.fromstring(response.content).get('lang'), 'en-US')
        self.assertTrue(response.url.endswith(self.url))

        # The address of the page with an error cannot be opened with a link.
        page = html.fromstring(self._post('/send', '/traveller').content)
        response = self.url_open(page.xpath("//header//a[@lang='fr-FR']/@href")[0])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(html.fromstring(response.content).get('lang'), 'fr-FR')

    def test_countries_in_alphabetical_order(self):
        self.spain.name = "Ôspain"
        page = html.fromstring(self._get_page('/traveller').content)
        names = page.xpath("//select[@name='nationality_id']/option/text()")
        self.assertLess(names.index("Oman"), names.index("Ôspain"))
        self.assertLess(names.index("Ôspain"), names.index("Pakistan"))

    def test_signature_checks(self):
        traveller = self._add_traveller()
        path = f'/traveller/{traveller.id}/sign'
        for signature in ('', 'data:image/png;base64,AAAA', 'data:text/html;base64,AAAA',
                          make_signature_url(drawn=False)):
            response = self._post(path, path, signature=signature)
            self.assertIn('role="alert"', response.text)
            self.assertFalse(traveller.signature)

    def test_sign_again(self):
        self.stay.guest_count = 1
        traveller = self._add_traveller()
        self._sign(traveller)
        traveller.signed_at = self.now - timedelta(hours=1)
        path = f'/traveller/{traveller.id}/sign'
        self.assertIn(path, self._get_page().text)
        self._post(path, path, signature=make_signature_url())
        self.assertGreaterEqual(traveller.signed_at, self.now)
        # Once the form has been sent, only the host can remove a signature.
        self._post('/send')
        self.assertEqual(self.stay.state, 'review')
        response = self.url_open(self.url + path)
        self.assertTrue(response.url.endswith(self.url))
        self.assertNotIn('/sign', response.text)

    def test_limits(self):
        with mute_logger('odoo.http'):
            response = self.url_open(self.url + '/traveller', data=self._get_adult_post())
        self.assertEqual(response.status_code, 400, "The CSRF token is mandatory")
        self.assertFalse(self.stay.traveller_ids)
        for number in range(7):
            self._add_traveller(document_number=f"P{number}00000", document_type='passport')
        self._post('/traveller', f'/traveller/{self.stay.traveller_ids[0].id}', **self._get_adult_post())
        self.assertEqual(len(self.stay.traveller_ids), 7, "Two expected and five more")

    def test_late_signature(self):
        self.stay.guest_count = 1
        traveller = self._add_traveller()
        self.guest_property.allow_late_signature = False
        self._post('/send')
        self.assertEqual(self.stay.state, 'waiting')
        self.guest_property.allow_late_signature = True
        response = self._post('/send')
        self.assertEqual(self.stay.state, 'review')
        self.assertIn(f'/traveller/{traveller.id}/sign', response.text)
        path = f'/traveller/{traveller.id}/sign'
        self._post(path, path, signature=make_signature_url())
        self.assertEqual(traveller.signature_state, 'signed')
        self.stay.action_complete()
        self.assertNotIn('/sign', self._get_page().text)

    def test_credit(self):
        self.assertNotIn("yndaris.com", self._get_page().text)
        self.guest_property.show_credit = True
        text = self._get_page().text
        self.assertEqual(text.count("Powered by Myndaris"), 1)
        self.assertIn('rel="nofollow noopener"', text)

    def test_download_book(self):
        self._complete()
        day = self.guest_property._to_local(self.stay.checkin).date()
        book = self.env['myndaris.guest.book'].with_user(self.manager).create({
            'date_from': day, 'date_to': day, 'property_ids': self.guest_property.ids})
        url = f'/myndaris_guest_register/book/{book.id}'
        self.authenticate('guest_register_manager', 'guest_register_manager')
        response = self.url_open(url)
        self.assertEqual(response.status_code, 200)
        self.assertIn('text/csv', response.headers['Content-Type'])
        self.assertIn("12345678Z", response.text)
        self.authenticate('guest_register_user', 'guest_register_user')
        self.assertEqual(self.url_open(url).status_code, 404)
