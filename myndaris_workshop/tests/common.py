import io

from PIL import Image

from odoo.fields import Command
from odoo.tests import TransactionCase, new_test_user
from odoo.tools import BinaryBytes


def make_image(color='#2F6B3C'):
    stream = io.BytesIO()
    Image.new('RGB', (64, 48), color).save(stream, 'PNG')
    return stream.getvalue()


def binary_value(content):
    """Value to write in a binary field."""
    return BinaryBytes(content)


class WorkshopCommon(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.write({
            'myndaris_workshop_warranty_months': 3,
            'myndaris_workshop_warranty_distance': 2000,
            'myndaris_workshop_warranty_industrial_days': 15,
            'myndaris_workshop_validity_days': 15,
            'myndaris_workshop_ready_mail': True,
            'myndaris_workshop_reminders': True,
            'myndaris_workshop_reminder_days': 30,
            'myndaris_workshop_photo_months': 0,
        })
        cls.mechanic_user = cls._create_user(
            'workshop_mechanic', 'myndaris_workshop.group_workshop_user')
        cls.adviser = cls._create_user(
            'workshop_adviser',
            'myndaris_workshop.group_workshop_user,sales_team.group_sale_salesman_all_leads')
        cls.partner = cls.env['res.partner'].create({
            'name': "Workshop Customer", 'email': 'customer@example.com', 'street': "Main Street 1"})
        cls.make = cls.env['myndaris.workshop.make'].create({'name': "Norden"})
        cls.vehicle = cls.env['myndaris.workshop.vehicle'].create({
            'license_plate': "1234 bbb",
            'make_id': cls.make.id,
            'model_name': "Ibex",
            'partner_id': cls.partner.id,
        })
        cls.labour = cls.env.ref('myndaris_workshop.product_labour')
        cls.service = cls.env.ref('myndaris_workshop.workshop_service_oil')
        cls.order = cls._create_order(odometer_in=80000)

    @classmethod
    def _create_user(cls, login, groups):
        return new_test_user(
            cls.env, login=login, groups=groups, company_id=cls.company.id,
            company_ids=[Command.set(cls.company.ids)])

    @classmethod
    def _create_order(cls, **values):
        return cls.env['myndaris.workshop.order'].create({
            'vehicle_id': cls.vehicle.id,
            'request': "Noise when braking",
            'user_id': cls.adviser.id,
            **values,
        })

    @classmethod
    def _create_estimate(cls, order=None, **values):
        order = order or cls.order
        action = order.with_user(cls.adviser).action_create_estimate()
        estimate = cls.env['sale.order'].browse(action['res_id'])
        estimate.write({
            'order_line': [Command.create({'product_id': cls.labour.id, 'product_uom_qty': 2})],
            **values,
        })
        return estimate

    def _set_stage(self, order, state):
        order.stage_id = self.env['myndaris.workshop.stage'].search([('state', '=', state)], limit=1)
