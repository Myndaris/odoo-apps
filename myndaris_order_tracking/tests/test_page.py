import re
from unittest.mock import patch

from odoo.tests import HttpCase, tagged

from odoo.addons.myndaris_order_tracking.controllers import main
from odoo.addons.myndaris_order_tracking.models import tracking_attempt

from .common import TrackingData


@tagged('post_install', '-at_install')
class TestTrackingPage(TrackingData, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.set_up_tracking()
        # Without a domain, the website answers in the address of the tests.
        cls.website.domain = False

    def open(self, url, **kwargs):
        return self.url_open(url, timeout=60, **kwargs)

    def search_order(self, number, proof, **kwargs):
        token = re.search(r'name="csrf_token" value="([^"]+)"', self.open('/track-order').text)[1]
        return self.open(
            '/track-order', data={'order_number': number, 'order_proof': proof, 'csrf_token': token}, **kwargs)

    def get_path(self, order=None):
        return '/track-order/' + (order or self.order).myndaris_tracking_url.split('/track-order/')[1]

    def assertPrivate(self, response):
        self.assertIn('noindex', response.headers['X-Robots-Tag'])
        self.assertIn('no-store', response.headers['Cache-Control'])
        self.assertEqual(response.headers['Referrer-Policy'], 'same-origin')

    def test_form_to_order(self):
        response = self.open('/track-order')
        self.assertEqual(response.status_code, 200)
        self.assertPrivate(response)
        response = self.search_order(self.order.name, 'alba@example.com')
        self.assertTrue(response.url.endswith(f'/track-order/{self.order.id}'), response.url)
        self.assertIn(self.order.name, response.text)
        self.assertIn("Oak Chair", response.text)
        self.assertPrivate(response)

    def test_nothing_personal(self):
        """ Nothing that the page must not show is in its code either. """
        self.order.write({'client_order_ref': "SECRET-REF", 'note': "<p>Secret terms</p>"})
        self.order.order_line[0].name = "Oak Chair\nEngraving: For my love Ana"
        self.order._portal_ensure_token()
        page = self.open(self.get_path()).text
        self.assertIn("Oak Chair", page)
        for secret in (
            "Alba", "Hidden Street", "111 222", "08 001", "08001", "123.45", "246.9", "SECRET-REF", "Secret terms",
            "Ana", "CH-1", self.order.access_token, self.order._get_myndaris_tracking_signature(),
        ):
            self.assertNotIn(secret, page)

    def test_same_answer_to_all_the_wrong_data(self):
        draft = self.make_order(confirm=False)
        answers = set()
        with patch.object(main, 'SECONDS_WITHOUT_RESULT', 0):
            for number, proof in (
                (self.order.name, 'other@example.com'), ('S99999999', 'other@example.com'),
                (draft.name, 'alba@example.com'), (self.order.name, '99999'), ('S99999999', '99999'),
            ):
                response = self.search_order(number, proof)
                self.assertEqual(response.status_code, 200)
                page = re.sub(r'(csrf_token"? ?[:v=]?[^>,]*)', '', response.text)
                page = page.replace(f'value="{number}"', '').replace(f'value="{proof}"', '')
                answers.add(page)
                self.assertNotIn(str(self.order.id), response.headers.get('Set-Cookie', ''))
        self.assertEqual(len(answers), 1)
        self.assertIn("We cannot find an order with this data", answers.pop())

    def test_same_time(self):
        """ The wrong answers wait for what is left of the same time. """
        with patch.object(main.time, 'sleep') as sleep:
            self.search_order(self.order.name, 'other@example.com')
            self.search_order('S99999999', 'other@example.com')
        self.assertEqual(len([call for call in sleep.call_args_list if call.args[0] <= main.SECONDS_WITHOUT_RESULT]), 2)

    def test_order_number_is_not_enough(self):
        response = self.open(f'/track-order/{self.order.id}')
        self.assertTrue(response.url.endswith('/track-order'), response.url)
        self.assertNotIn(self.order.name, response.text)
        response = self.search_order(self.order.name, '')
        self.assertIn("fill in both fields", response.text)

    def test_wrong_requests(self):
        response = self.open('/track-order', data={'order_number': self.order.name, 'order_proof': 'alba@example.com'})
        self.assertEqual(response.status_code, 400, "Without the token of the form")
        self.website.myndaris_tracking_identify = 'email'
        self.assertIn("valid email", self.search_order(self.order.name, '08001').text)

    def test_private_link(self):
        path = self.get_path()
        response = self.open(path)
        self.assertTrue(response.url.endswith(f'/track-order/{self.order.id}'), "The signature is not in the address")
        self.assertIn(self.order.name, response.text)

        other = self.make_order()
        signature = path.rsplit('/', 1)[1]
        for wrong in (
            f'/track-order/{other.id}/{signature}', f'/track-order/{self.order.id}/{"0" * 32}',
            f'/track-order/{self.order.id}/%C3%B1', f'/track-order/99999999999/{signature}',
        ):
            with self.subTest(wrong=wrong):
                response = self.open(wrong)
                self.assertEqual(response.status_code, 200)
                self.assertIn("no longer valid", response.text)

        self.order.action_renew_myndaris_tracking_link()
        self.assertIn("no longer valid", self.open(path).text)
        self.assertTrue(self.open(f'/track-order/{self.order.id}').url.endswith('/track-order'))
        self.assertIn(self.order.name, self.open(self.get_path()).text)

    def test_how_to_contact(self):
        for email, phone, text in (
            ('hello@shop.example.com', '+34 600 000 000', "Write to us or call us"),
            ('hello@shop.example.com', False, "Write to us and we will help you"),
            (False, '+34 600 000 000', "Call us and we will help you"),
        ):
            with self.subTest(text=text):
                self.company.write({'email': email, 'phone': phone})
                self.assertIn(text, self.open('/track-order').text)
        self.company.write({'email': False, 'phone': False})
        self.assertNotIn('o_mot_contact', self.open('/track-order').text)

    def test_too_many_searches(self):
        with patch.object(tracking_attempt, 'MAX_BY_EMAIL_DAY', 1), patch.object(main, 'SECONDS_WITHOUT_RESULT', 0):
            self.assertIn("We cannot find an order", self.search_order('S99999999', 'alba@example.com').text)
            page = self.search_order(self.order.name, 'alba@example.com').text
        self.assertIn("too many attempts with this email", page)
        self.assertNotIn("Oak Chair", page)
        self.assertIn("Oak Chair", self.open(self.get_path()).text, "The private link always works")

    def test_note_and_markup(self):
        self.order.myndaris_tracking_note = "Waiting <script>alert(1)</script>"
        page = self.open(self.get_path()).text
        self.assertIn("Waiting &lt;script&gt;", page)

    def test_switched_off(self):
        path = self.get_path()
        self.assertIn('href="/track-order"', self.open('/contactus').text)
        self.website.myndaris_tracking_footer = False
        self.assertNotIn('href="/track-order"', self.open('/contactus').text)
        self.website.write({'myndaris_tracking_enabled': False, 'myndaris_tracking_footer': True})
        self.assertNotIn('href="/track-order"', self.open('/contactus').text)
        for url in ('/track-order', path, f'/track-order/{self.order.id}'):
            self.assertEqual(self.open(url).status_code, 404)

    def test_button_after_the_purchase(self):
        self.authenticate(None, None, session_extra={'sale_last_order_id': self.order.id})
        button = f'href="{self.order.myndaris_tracking_url}"'
        response = self.open('/shop/confirmation')
        self.assertIn('/shop/confirmation', response.url)
        self.assertEqual(response.text.count(button), 1)
        self.website.myndaris_tracking_enabled = False
        self.assertNotIn(button, self.open('/shop/confirmation').text)

    def test_credit(self):
        credit = '<a href="https://myndaris.com/" target="_blank" rel="nofollow noopener"'
        for url in ('/track-order', self.get_path()):
            self.website.myndaris_tracking_credit = False
            self.assertNotIn("Powered by Myndaris", self.open(url).text)
            self.assertNotIn("myndaris.com", self.open(url).text)
            self.website.myndaris_tracking_credit = True
            page = self.open(url).text
            self.assertEqual(page.count(credit), 1)
            self.assertEqual(page.count("Powered by Myndaris"), 1)

    def test_not_in_the_sitemap(self):
        self.assertNotIn('track-order', self.open('/sitemap.xml').text)
