import base64
import io
from datetime import timedelta

from PIL import Image, ImageDraw

from odoo import fields
from odoo.tests import TransactionCase, new_test_user
from odoo.tools import BinaryBytes


def make_signature(drawn=True):
    """Return a PNG like the one of the signature box."""
    image = Image.new('RGBA', (300, 120), (0, 0, 0, 0))
    if drawn:
        ImageDraw.Draw(image).line([(20, 90), (120, 30), (200, 95), (280, 40)], fill='black', width=4)
    output = io.BytesIO()
    image.save(output, 'PNG')
    return output.getvalue()


def make_signature_url(drawn=True):
    return 'data:image/png;base64,' + base64.b64encode(make_signature(drawn)).decode()


class GuestRegisterCommon(TransactionCase):
    _test_user_groups = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(
            cls.env, login='guest_register_user', email='user@example.com',
            groups='myndaris_guest_register.group_user')
        cls.manager = new_test_user(
            cls.env, login='guest_register_manager', email='manager@example.com',
            groups='myndaris_guest_register.group_manager')
        cls.employee = new_test_user(
            cls.env, login='guest_register_employee', groups='base.group_user')
        cls.spain = cls.env.ref('base.es')
        cls.guest_property = cls.env['myndaris.guest.property'].create({
            'name': "Olive Tree House",
            'user_id': cls.manager.id,
            'city': "Ronda",
        })
        cls.now = fields.Datetime.now().replace(microsecond=0)
        cls.stay = cls.env['myndaris.guest.stay'].create({
            'property_id': cls.guest_property.id,
            'checkin': cls.now + timedelta(days=2),
            'checkout': cls.now + timedelta(days=5),
            'guest_count': 2,
            'contact_name': "Lucia Contact",
            'contact_email': 'guest@example.com',
            'contact_phone': '600 000 000',
        })

    def _get_adult(self, **values):
        return {
            'first_name': "Anna",
            'surname1': "Martin",
            'surname2': "Lopez",
            'sex': 'female',
            'birth_date': fields.Date.to_date('1985-04-12'),
            'nationality_id': self.spain.id,
            'document_type': 'dni',
            'document_number': '12345678Z',
            'support_number': 'ABC123456',
            'street': "Calle Mayor 1",
            'zip': "28001",
            'city': "Madrid",
            'country_id': self.spain.id,
            'mobile': "+34 600 000 000",
            'email': 'anna@example.com',
            **values,
        }

    def _add_traveller(self, stay=None, **values):
        return self.env['myndaris.guest.traveller'].create({
            **self._get_adult(), 'stay_id': (stay or self.stay).id, **values})

    def _sign(self, traveller):
        traveller.signature = BinaryBytes(make_signature())

    def _complete(self, stay=None):
        stay = stay or self.stay
        self._add_traveller(stay, signed_on_paper=True)
        stay.action_complete()
        return stay
