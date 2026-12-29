from unittest.mock import patch

from lxml import html

from odoo.fields import Command
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.myndaris_withdrawal_button.controllers import main
from odoo.addons.website_sale.tests.common import WebsiteSaleCommon


@tagged('post_install', '-at_install')
class TestWithdrawalController(HttpCase, WebsiteSaleCommon):
    _test_user_groups = None  # keep the superuser environment in the test methods

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.portal_user = new_test_user(
            cls.env, login='withdrawal_portal', groups='base.group_portal',
            name="Portal Customer", email='portal@example.com')
        # The test website may be a new one: the requests without a known domain go to the first one.
        cls.website.write({'withdrawal_enabled': True, 'sequence': -1})
        cls.order = cls.env['sale.order'].create({
            'partner_id': cls.portal_user.partner_id.id,
            'website_id': cls.website.id,
            'order_line': [Command.create({'product_id': cls.service_product.id})],
        })
        cls.order.action_confirm()

    def setUp(self):
        super().setUp()
        # The limit per visitor is kept in memory: do not share it between tests.
        main._recent_statements.clear()
        self.addCleanup(main._recent_statements.clear)

    def _requests(self):
        return self.env['myndaris.withdrawal.request'].sudo().search(
            [('website_id', '=', self.website.id)])

    def _get_form(self, response, action):
        """Return the values of the hidden and text inputs of the form with the given action."""
        forms = html.fromstring(response.content).xpath(f"//form[contains(@action, '{action}')]")
        self.assertEqual(len(forms), 1, f"The page must have the form {action}")
        return {
            field.get('name'): field.get('value') or ''
            for field in forms[0].xpath(".//input[@name]")
        }

    def test_guest_two_steps(self):
        response = self.url_open('/withdrawal')
        self.assertEqual(response.status_code, 200)
        data = self._get_form(response, '/withdrawal/review')
        data.update(
            order_reference=self.order.name, customer_name="Portal Customer",
            email='portal@example.com', details="All")
        response = self.url_open('/withdrawal/review', data=data)
        self.assertIn("Confirm withdrawal", response.text)
        self.assertFalse(self._requests(), "Nothing is registered before the confirmation")

        data = self._get_form(response, '/withdrawal/submit')
        self.assertNotIn('order_id', data, "The page must not tell that the order exists")
        data['details'] = "All"
        response = self.url_open('/withdrawal/submit', data=data)
        self.assertTrue(response.url.endswith('/withdrawal/done'))
        withdrawal = self._requests()
        self.assertEqual(len(withdrawal), 1)
        self.assertEqual(withdrawal.order_id, self.order)
        self.assertEqual(withdrawal.details, "All")
        self.assertIn(withdrawal.name, response.text)

    def test_guest_errors(self):
        data = self._get_form(self.url_open('/withdrawal'), '/withdrawal/review')
        data.update(order_reference='', customer_name="See www.example.com", email='nothing')
        response = self.url_open('/withdrawal/submit', data=data)
        page = html.fromstring(response.content)
        fields = page.xpath("//input[@aria-invalid]")
        self.assertEqual(len(fields), 3)
        for field in fields:
            for description_id in field.get('aria-describedby').split():
                self.assertEqual(len(page.xpath(f"//*[@id='{description_id}']")), 1)
            error_id = f"{field.get('id')}_error"
            self.assertIn(error_id, field.get('aria-describedby').split())
            self.assertTrue(page.xpath(f"//*[@id='{error_id}']")[0].text_content().strip())
        self.assertFalse(self._requests())

    def test_guest_cannot_send_links(self):
        """The name and the number go in an e-mail to any address: they cannot be an advert."""
        for values, field in (
            ({'order_reference': "Win 500 EUR at premios-tienda.com"}, 'order_reference'),
            ({'order_reference': "premios-tienda.com"}, 'order_reference'),
            ({'order_reference': "UNKNOWN1", 'customer_name': "Write to me@example.com"}, 'customer_name'),
            ({'order_reference': "UNKNOWN1", 'customer_name': "Call 900 123 456"}, 'customer_name'),
        ):
            with self.subTest(values=values):
                response = self._submit_as_guest(**values)
                self.assertEqual(
                    html.fromstring(response.content).xpath("//input[@aria-invalid]/@name"), [field])
        self.assertFalse(self._requests())

        # A dot in a real name is not an error, but it can never become a link.
        self._submit_as_guest(order_reference='UNKNOWN1', customer_name="Go to premios-tienda.com")
        self.assertEqual(self._requests().customer_name, "Go to premios-tienda. com")

    def _submit_as_guest(self, **values):
        data = self._get_form(self.url_open('/withdrawal'), '/withdrawal/review')
        data.update(customer_name="Portal Customer", email='portal@example.com', details="All")
        data.update(values)
        return self.url_open('/withdrawal/submit', data=data)

    def test_guest_same_answer_over_email_limit(self):
        """The page must not tell whether an order exists, not even over the limit of e-mails."""
        path = 'odoo.addons.myndaris_withdrawal_button.models.withdrawal_request'
        with patch(f'{path}.MAX_UNMATCHED_PER_ADDRESS_DAY', 0):
            for reference in ('UNKNOWN0', self.order.name):
                response = self._submit_as_guest(order_reference=reference)
                self.assertTrue(response.url.endswith('/withdrawal/done'))
        requests = self._requests()
        unmatched = requests.filtered(lambda r: r.order_reference == 'UNKNOWN0')
        self.assertEqual(len(unmatched), 1)
        self.assertFalse(unmatched.acknowledged_at)
        self.assertTrue((requests - unmatched).acknowledged_at)

    def test_visitor_limit(self):
        with patch.object(main, 'MAX_PER_VISITOR_HOUR', 1):
            response = self._submit_as_guest(order_reference='UNKNOWN1')
            self.assertTrue(response.url.endswith('/withdrawal/done'))
            for reference in ('UNKNOWN2', self.order.name):
                response = self._submit_as_guest(order_reference=reference)
                self.assertFalse(response.url.endswith('/withdrawal/done'))
                self.assertIn("too many requests from your connection", response.text)
        self.assertEqual(len(self._requests()), 1)

    def test_guest_cannot_use_order_id(self):
        data = self._get_form(self.url_open('/withdrawal'), '/withdrawal/review')
        data.update(
            order_id=self.order.id, access_token='wrong', order_reference='', customer_name="Guest",
            email='guest@example.com')
        response = self.url_open('/withdrawal/review', data=data)
        self.assertNotIn(self.order.name, response.text)
        self.assertNotIn("Confirm withdrawal", response.text)

    def test_portal_customer(self):
        self.authenticate('withdrawal_portal', 'withdrawal_portal')
        response = self.url_open('/withdrawal')
        options = html.fromstring(response.content).xpath("//select[@name='order_id']/option/@value")
        self.assertIn(str(self.order.id), options)

        response = self.url_open(self.order.get_portal_url())
        # Once in the sidebar and once for the screens where the sidebar is hidden.
        self.assertEqual(
            len(html.fromstring(response.content).xpath(
                "//a[contains(@class, 'o_myndaris_withdrawal_button')]")), 2)
        response = self.url_open(self.order.get_portal_url(suffix='/withdraw'))
        data = self._get_form(response, '/withdrawal/review')
        self.assertEqual(data['order_id'], str(self.order.id))
        self.assertEqual(data['email'], 'portal@example.com')

        # Step 2 warns that the comments will not go to an address that is not the one of the order.
        data.update(customer_name="Portal Customer")
        for email, warned in (('portal@example.com', False), ('other@example.com', True)):
            data['email'] = email
            page = html.fromstring(self.url_open('/withdrawal/review', data=data).content)
            warnings = page.xpath("//div[@id='wrap']//div[contains(@class, 'alert-warning')]")
            self.assertEqual(bool(warnings), warned)

    def test_portal_card(self):
        def get_card():
            cards = html.fromstring(self.url_open('/my').content).xpath(
                "//div[contains(@class, 'o_portal_index_card')][a[@href='/withdrawal']]")
            self.assertEqual(len(cards), 1)
            return cards[0]

        self.authenticate('withdrawal_portal', 'withdrawal_portal')
        card = get_card()
        self.assertNotIn('d-none', card.get('class').split())
        self.assertIn("Withdraw from contract here", card.text_content())

        self.website.withdrawal_button_label = "Cancel my purchase"
        card = get_card()
        self.assertIn("Cancel my purchase", card.text_content())
        self.assertNotIn("Withdraw from contract here", card.text_content())

        self.website.withdrawal_enabled = False
        self.assertIn('d-none', get_card().get('class').split())

    def test_portal_other_number(self):
        """The number of another order is never ignored because of the order chosen in the list."""
        self.authenticate('withdrawal_portal', 'withdrawal_portal')
        response = self.url_open('/withdrawal')
        data = self._get_form(response, '/withdrawal/review')
        # The only order is the one the browser selects.
        selected = html.fromstring(response.content).xpath(
            "//select[@name='order_id']/option[@selected or position() = 1]/@value")
        self.assertEqual(selected, [str(self.order.id)])

        data.update(order_id=self.order.id, order_reference='S99999')
        for step in ('review', 'submit'):
            response = self.url_open(f'/withdrawal/{step}', data=data)
            page = html.fromstring(response.content)
            self.assertEqual(
                page.xpath("//input[@aria-invalid]/@name"), ['order_reference'])
            self.assertEqual(page.xpath("//input[@name='order_reference']/@value"), ['S99999'])
            self.assertEqual(
                page.xpath("//select[@name='order_id']/option[@selected]/@value"), [''],
                "The list must be shown again, with the other order selected")
        self.assertFalse(self._requests())

        # The same number is not a contradiction, and "Another order" uses the number.
        for order_id, reference, expected in (
            (self.order.id, f'#{self.order.name.lower()}', self.order.name),
            ('', 'S99999', 'S99999'),
        ):
            data.update(order_id=order_id, order_reference=reference)
            response = self.url_open('/withdrawal/review', data=data)
            data_2 = self._get_form(response, '/withdrawal/submit')
            self.assertEqual(data_2['order_reference'], expected)

    def test_disabled(self):
        self.assertIn('o_myndaris_withdrawal_footer', self.url_open('/').text)
        self.website.withdrawal_enabled = False
        self.assertNotIn('o_myndaris_withdrawal_footer', self.url_open('/').text)
        self.assertEqual(self.url_open('/withdrawal').status_code, 404)
