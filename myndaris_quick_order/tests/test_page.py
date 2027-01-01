from lxml import html

from odoo.exceptions import ValidationError
from odoo.tests import tagged

from .common import URL, QuickOrderCase


@tagged('post_install', '-at_install')
class TestQuickOrderPage(QuickOrderCase):

    def open(self, url=URL):
        return self.url_open(url, timeout=60, allow_redirects=False)

    def get_page(self, url=URL):
        response = self.open(url)
        self.assertEqual(response.status_code, 200)
        return html.fromstring(response.content)

    def has_menu_link(self):
        return bool(self.get_page('/contactus').xpath(f'//header//a[@href="{URL}"]'))

    def test_everybody(self):
        page = self.get_page()
        self.assertTrue(page.xpath('//div[contains(@class, "o_myndaris_quick_order ")]'))
        self.assertTrue(page.xpath('//a[contains(@href, "/web/login?redirect=/shop/quick-order")]'))
        self.assertTrue(self.has_menu_link())
        self.assertIn('error', self.ask('customer'))
        self.assertIn('error', self.ask('list/save', name='A', lines=self.get_lines(('DESK-01', 1))))
        self.sign_in(self.anna)
        self.assertTrue(self.get_page().xpath('//form[contains(@class, "o_mqo_save")]'))

    def test_the_draft_goes_with_the_customer(self):
        form = '//div[contains(@class, "o_myndaris_quick_order ")]'
        visitor, = self.get_page().xpath(form)
        self.assertFalse(visitor.get('data-visitor-storage-key'))
        keys = {visitor.get('data-storage-key')}
        for user in (self.anna, self.ben):
            self.sign_in(user)
            customer, = self.get_page().xpath(form)
            self.assertEqual(customer.get('data-visitor-storage-key'), visitor.get('data-storage-key'))
            keys.add(customer.get('data-storage-key'))
        self.assertEqual(len(keys), 3)

    def test_signed_in_customers(self):
        self.website.myndaris_quick_order_access = 'signed_in'
        response = self.open()
        self.assertEqual(response.status_code, 303)
        self.assertIn('/web/login', response.headers['Location'])
        self.assertFalse(self.has_menu_link())
        for route in ('check', 'add', 'import', 'search', 'customer'):
            self.assertEqual(list(self.ask(route)), ['error'])
        self.sign_in(self.anna)
        self.get_page()
        self.assertTrue(self.has_menu_link())

    def test_customers_with_a_tag(self):
        wholesale, big = self.env['res.partner.category'].create([{'name': "Wholesale"}, {'name': "Big"}])
        big.parent_id = wholesale
        self.website.write({
            'myndaris_quick_order_access': 'tag', 'myndaris_quick_order_tag_ids': wholesale.ids})
        self.sign_in(self.anna)
        self.assertFalse(self.get_page().xpath('//div[contains(@class, "o_myndaris_quick_order ")]'))
        self.assertFalse(self.has_menu_link())
        self.assertIn('error', self.ask('check', lines=self.get_lines(('DESK-01', 1))))
        # The tag of the company is enough.
        self.company.category_id = big
        self.assertTrue(self.get_page().xpath('//div[contains(@class, "o_myndaris_quick_order ")]'))
        self.assertTrue(self.has_menu_link())
        self.assertEqual(self.check(('DESK-01', 1))[0]['status'], 'ok')

    def test_nobody(self):
        self.website.myndaris_quick_order_access = 'nobody'
        self.assertEqual(self.open().status_code, 404)
        self.assertFalse(self.has_menu_link())
        self.assertIn('error', self.ask('check', lines=[]))

    def test_shop_only_for_signed_in_customers(self):
        self.assertTrue(self.has_menu_link())
        self.website.ecommerce_access = 'logged_in'
        self.assertFalse(self.has_menu_link())
        self.assertEqual(self.open().status_code, 303)
        self.assertIn('error', self.ask('check', lines=[]))

    def test_links(self):
        link = '//p[contains(@class, "o_myndaris_quick_order_cart_link")]'
        self.assertTrue(self.get_page('/shop/cart').xpath(link))
        self.website.write({'myndaris_quick_order_menu': False, 'myndaris_quick_order_cart_link': False})
        self.assertFalse(self.get_page('/shop/cart').xpath(link))
        self.assertFalse(self.has_menu_link())

    def test_credit(self):
        self.assertNotIn('Myndaris', self.get_page().text_content())
        self.website.myndaris_quick_order_credit = True
        link, = self.get_page().xpath('//a[@href="https://myndaris.com/"]')
        self.assertEqual((link.text, link.get('rel'), link.get('target')),
                         ('Powered by Myndaris', 'nofollow noopener', '_blank'))
        self.assertNotIn('Myndaris', self.get_page('/shop').text_content())

    def test_too_many_requests(self):
        answers = [self.ask('import', text='DESK-01;1') for _index in range(21)]
        self.assertNotIn('error', answers[19])
        self.assertEqual(list(answers[20]), ['error'])
        # Each customer has their own limit.
        self.sign_in(self.anna)
        self.assertNotIn('error', self.ask('import', text='DESK-01;1'))

    def test_too_many_lines(self):
        lines = self.get_lines(*[('DESK-01', 1)] * 300)
        for _index in range(5):
            self.assertNotIn('error', self.ask('check', lines=lines))
            self.assertNotIn('error', self.ask('import', text='DESK-01;1\n' * 300))
        for route, params in (
            ('check', {'lines': lines}), ('import', {'text': 'DESK-01;1\n' * 300}), ('add', {'lines': lines}),
        ):
            self.assertEqual(list(self.ask(route, **params)), ['error'])
        self.assertFalse(self.get_cart())
        # To search does not count lines, and each customer has their own limit.
        self.assertTrue(self.ask('search', text='DESK')['products'])
        self.sign_in(self.anna)
        self.assertNotIn('error', self.ask('check', lines=lines))

    def test_wrong_settings(self):
        for values in ({'myndaris_quick_order_max_lines': 0}, {'myndaris_quick_order_max_lines': 5000},
                       {'myndaris_quick_order_list_months': -1}):
            with self.subTest(values=values), self.assertRaises(ValidationError):
                self.website.write(values)
