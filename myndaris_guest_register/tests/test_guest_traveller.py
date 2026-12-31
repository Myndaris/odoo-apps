from dateutil.relativedelta import relativedelta

from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.myndaris_guest_register.tests.common import GuestRegisterCommon


@tagged('post_install', '-at_install')
class TestGuestTraveller(GuestRegisterCommon):

    def _get_problems(self, **values):
        traveller = self.env['myndaris.guest.traveller'].new({
            **self._get_adult(), 'stay_id': self.stay.id, **values})
        return traveller._get_problems(others=self.stay.traveller_ids)

    def _get_last_note(self):
        return self.env['mail.message'].search([
            ('model', '=', self.stay._name), ('res_id', '=', self.stay.id)], order='id desc', limit=1).body

    def test_complete_adult(self):
        self.assertEqual(self._get_problems(), ([], {}))

    def test_missing_fields(self):
        missing, wrong = self._get_problems(surname2=False, support_number=False, zip=False)
        self.assertEqual(set(missing), {'surname2', 'support_number', 'zip'})
        self.assertFalse(wrong)
        # A passport has no support number, and many countries only use one surname.
        france = self.env.ref('base.fr')
        self.assertEqual(self._get_problems(
            document_type='passport', document_number='12AB34567', support_number=False, surname2=False,
            nationality_id=france.id, country_id=france.id, zip=False), ([], {}))

    def test_document_numbers(self):
        """Known valid and invalid numbers of each type."""
        for document_type, number, support, field in (
            ('dni', '12345678A', 'ABC123456', 'document_number'),
            ('dni', '1234567Z', 'ABC123456', 'document_number'),
            ('dni', '12345678Z', 'AB1234567', 'support_number'),
            ('tie', 'X1234567L', 'E12345678', None),
            ('tie', 'Y1234567X', '12345678', None),
            ('tie', 'X1234567A', 'E12345678', 'document_number'),
            ('tie', 'X1234567L', 'ABC123456', 'support_number'),
            ('passport', 'AB', False, 'document_number'),
        ):
            with self.subTest(document_type=document_type, number=number, support=support):
                nationality = self.spain if document_type == 'dni' else self.env.ref('base.uk')
                missing, wrong = self._get_problems(
                    document_type=document_type, document_number=number, support_number=support,
                    nationality_id=nationality.id)
                self.assertFalse(missing)
                self.assertEqual(list(wrong), [field] if field else [])

    def test_document_type(self):
        _missing, wrong = self._get_problems(nationality_id=self.env.ref('base.fr').id)
        self.assertIn('document_type', wrong, "Only Spanish nationals have a DNI")
        _missing, wrong = self._get_problems(document_type='none', document_number=False)
        self.assertIn('document_type', wrong, "An adult needs a document")

    def test_occasional_host_does_not_need_support_number(self):
        self.guest_property.activity_type = 'occasional'
        self.assertEqual(self._get_problems(support_number=False), ([], {}))

    def test_minors(self):
        adult = self._add_traveller()
        day = self.guest_property._to_local(self.stay.checkin).date()
        child = {
            'document_type': 'none', 'document_number': False, 'support_number': False,
            'birth_date': day - relativedelta(years=6), 'mobile': False, 'email': False}
        missing, _wrong = self._get_problems(**child)
        self.assertEqual(set(missing), {'relationship', 'guardian_id'})
        self.assertEqual(
            self._get_problems(**child, relationship='child', guardian_id=adult.id), ([], {}))
        other_stay_adult = self._add_traveller(stay=self.stay.copy())
        _missing, wrong = self._get_problems(
            **child, relationship='child', guardian_id=other_stay_adult.id)
        self.assertIn('guardian_id', wrong)
        # From fourteen a minor can travel alone, with a document.
        self.assertEqual(self._get_problems(
            birth_date=day - relativedelta(years=16), relationship='none', document_number='00000000T'), ([], {}))

    def test_signature_from_fourteen(self):
        day = self.guest_property._to_local(self.stay.checkin).date()
        fourteen = self._add_traveller(birth_date=day - relativedelta(years=14))
        younger = self._add_traveller(birth_date=day - relativedelta(years=14) + relativedelta(days=1))
        self.assertEqual(fourteen.signature_state, 'missing')
        self.assertEqual(younger.signature_state, 'not_needed')
        self.assertEqual((fourteen.age, younger.age), (14, 13))

    def test_signature_is_only_for_the_signed_data(self):
        traveller = self._add_traveller()
        self._sign(traveller)
        traveller.with_user(self.user).write({'city': "Madrid", 'document_number': "12.345.678-Z"})
        self.assertTrue(traveller.signature, "Nothing has changed")
        traveller.with_user(self.user).first_name = "Marta"
        self.assertEqual(traveller.signature_state, 'missing')
        self.assertFalse(traveller.signed_at)
        self.assertIn("Traveller 1", self._get_last_note())
        self.assertNotIn("Marta", self._get_last_note())

    def test_remove_signature(self):
        traveller = self._add_traveller()
        self._sign(traveller)
        traveller.with_user(self.user).action_remove_signature()
        self.assertEqual(traveller.signature_state, 'missing')
        self.assertIn("Traveller 1", self._get_last_note())
        self._sign(traveller)
        self.stay.action_complete()
        with self.assertRaises(UserError):
            traveller.action_remove_signature()
        self.assertTrue(traveller.signature)

    def test_same_document_twice(self):
        self._add_traveller(document_number="12.345.678-z")
        self.assertEqual(self.stay.traveller_ids.document_number, '12345678Z')
        _missing, wrong = self._get_problems()
        self.assertIn('document_number', wrong)

    def test_contact(self):
        _missing, wrong = self._get_problems(mobile=False, email=False)
        self.assertIn('mobile', wrong)
        _missing, wrong = self._get_problems(mobile="call me", email="nothing")
        self.assertEqual(set(wrong), {'mobile', 'email'})

    def test_messages_do_not_repeat_the_data(self):
        """The errors may end up in the log of the server."""
        self._add_traveller(document_number='12345678A', email='nothing', surname1=False)
        with self.assertRaises(UserError) as error:
            self.stay.action_complete()
        message = str(error.exception)
        self.assertIn("Traveller 1", message)
        for text in ("Anna", "Lopez", '12345678', 'nothing'):
            self.assertNotIn(text, message)
