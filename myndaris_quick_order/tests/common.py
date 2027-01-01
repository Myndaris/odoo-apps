import json

from odoo.fields import Command
from odoo.tests import HttpCase, new_test_user

from odoo.addons.myndaris_quick_order.controllers import limits

URL = '/shop/quick-order'


class QuickOrderCase(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env['website'].search([], limit=1)
        cls.website.ecommerce_access = 'everyone'
        cls.desk = cls._create_product("Oak desk", 'DESK-01', 100, barcode='8400000000017')
        cls.lamp = cls._create_product("Desk lamp", 'LAMP-22', 20)
        cls.chair = cls._create_product("Office chair", 'CHAIR-5', 50)
        cls.company = cls.env['res.partner'].create({'name': "Sunny Offices", 'is_company': True})
        cls.anna = cls._create_customer('anna', cls.company)
        cls.ben = cls._create_customer('ben', cls.company)
        cls.stranger = cls._create_customer('stranger', cls.env['res.partner'])

    def setUp(self):
        super().setUp()
        limits._recent_requests.clear()

    @classmethod
    def _create_product(cls, name, reference, price, **values):
        return cls.env['product.template'].create({
            'name': name, 'default_code': reference, 'list_price': price, 'type': 'consu', 'is_published': True,
            'taxes_id': [Command.clear()], **values,
        }).product_variant_id

    @classmethod
    def _create_customer(cls, login, company):
        user = new_test_user(cls.env, login=f'quick_order_{login}', password=f'quick_order_{login}',
                             groups='base.group_portal', name=login.capitalize())
        user.partner_id.parent_id = company
        return user

    def enable(self, *features):
        """ Switch on features of the settings, such as price lists or units. """
        for feature in features:
            self.env.ref('base.group_user')._apply_group(self.env.ref(feature))
        self.env.registry.clear_cache()

    def sign_in(self, user):
        self.authenticate(user.login, user.login)

    def ask(self, route, **params):
        response = self.url_open(
            f'{URL}/{route}', json.dumps({'jsonrpc': '2.0', 'method': 'call', 'params': params}), timeout=60,
            headers={'Content-Type': 'application/json'})
        return response.json()['result']

    def check(self, *lines):
        """ Ask for some lines, written as (reference or product, quantity). """
        answer = self.ask('check', lines=self.get_lines(*lines))
        self.assertNotIn('error', answer)
        return answer['lines']

    def add(self, *lines):
        answer = self.ask('add', lines=self.get_lines(*lines))
        self.assertNotIn('error', answer)
        return answer

    def get_lines(self, *lines):
        return [{
            'key': str(index),
            'quantity': quantity,
            **({'text': what} if isinstance(what, str) else {'product_id': what.id}),
        } for index, (what, quantity) in enumerate(lines)]

    def get_cart(self, user=None):
        """ Return the last cart of a customer, or of the visitors. """
        partner = (user or self.website.user_id).partner_id
        return self.env['sale.order'].search(
            [('partner_id', '=', partner.id), ('website_id', '=', self.website.id)], order='id desc', limit=1)
