from odoo import fields
from odoo.tests import TransactionCase


class TrackingData:
    """ Sample data shared by the tests. """

    _test_user_groups = None

    @classmethod
    def set_up_tracking(cls):
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True, lang='en_US', tz='UTC'))
        cls.website = cls.env['website'].search([], limit=1)
        cls.website.write({
            'myndaris_tracking_enabled': True, 'myndaris_tracking_identify': 'both',
            'myndaris_tracking_contact_email': False, 'myndaris_tracking_contact_phone': False})
        cls.company = cls.website.company_id
        cls.company.write({'email': 'hello@shop.example.com', 'phone': '+34 600 000 000'})
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.company.ids))
        cls.partner = cls.env['res.partner'].create({
            'name': "Alba Secreta", 'email': '"Alba" <Alba@Example.com>', 'zip': "08 001", 'street': "Hidden Street 7",
            'phone': "+34 600 111 222", 'country_id': cls.env.ref('base.es').id})
        cls.chair, cls.lamp = cls.env['product.product'].create([
            {'name': "Oak Chair", 'type': 'consu', 'list_price': 123.45, 'default_code': "CH-1"},
            {'name': "Desk Lamp", 'type': 'consu', 'list_price': 67.89},
        ])
        cls.service = cls.env['product.product'].create({'name': "Assembly", 'type': 'service', 'list_price': 30})
        cls.order = cls.make_order()

    @classmethod
    def make_order(cls, products=None, confirm=True, **values):
        lines = products or [(cls.chair, 2), (cls.lamp, 1)]
        order = cls.env['sale.order'].create({
            'partner_id': cls.partner.id,
            'website_id': cls.website.id,
            'company_id': cls.company.id,
            'order_line': [fields.Command.create({
                'product_id': product.id, 'product_uom_qty': quantity}) for product, quantity in lines],
            **values,
        })
        if confirm:
            order.action_confirm()
        return order

    def get_tracking(self, order=None, **settings):
        if settings:
            self.website.write({f'myndaris_tracking_{name}': value for name, value in settings.items()})
        return (order or self.order)._get_myndaris_tracking(self.website.sudo())

    def get_steps(self, order=None):
        return [(step['name'], step['state']) for step in self.get_tracking(order)['steps']]

    def step(self, name):
        return self.env.ref(f'myndaris_order_tracking.step_{name}')


class TrackingCase(TrackingData, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.set_up_tracking()
