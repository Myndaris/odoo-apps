import io

from PIL import Image

from odoo.tests import TransactionCase, new_test_user
from odoo.tools import BinaryBytes


def make_image(width=600, height=800, color=(47, 107, 60), file_format='PNG', mode='RGB'):
    """ Return a plain image, ready for an image field. """
    stream = io.BytesIO()
    Image.new(mode, (width, height), color).save(stream, file_format)
    return BinaryBytes(stream.getvalue())


class BusinessCardCommon(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Card = cls.env['myndaris.business.card']
        cls.company = cls.env.company
        cls.company.partner_id.write({
            'street': "Calle Mayor 1", 'city': "Valencia", 'zip': "46001", 'country_id': cls.env.ref('base.es').id,
            'phone': "+34 600 000 001", 'email': "hello@example.com", 'website': "https://www.example.com",
        })
        cls.website = cls.env['website'].search([('company_id', '=', cls.company.id)], limit=1)
        cls.manager = new_test_user(
            cls.env, 'card_manager', groups='base.group_user,myndaris_business_card.group_card_manager')
        cls.employee = new_test_user(
            cls.env, 'card_employee', name="Ana García López", email="ana@example.com", groups='base.group_user')
        cls.card = cls.Card.create({
            'name': "Ana García López",
            'job_title': "Sales Manager",
            'partner_id': cls.employee.partner_id.id,
            'mobile': "+34 600 000 000",
            'email': "ana@example.com",
            'state': 'published',
        })
