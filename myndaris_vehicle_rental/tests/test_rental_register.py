import csv
import io
from datetime import timedelta

from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from .common import START, RentalCommon, binary_value, make_image


@tagged('post_install', '-at_install')
class TestRentalRegister(RentalCommon):

    def test_missing_data(self):
        booking = self._create_booking()
        driver = self._add_driver(booking)
        self.assertFalse(driver.register_missing)
        self.assertEqual(driver.document_number, "12345678Z")
        driver.document_number = "12345678A"
        self.assertTrue(driver.register_missing, "The letter does not match the number")
        driver.write({'document_number': "X1234567L", 'document_type': 'nie', 'surname2': False})
        self.assertFalse(driver.register_missing)
        driver.write({'mobile': False})
        self.assertTrue(driver.register_missing)
        self.assertTrue(booking.register_missing)

    def test_driver_warnings(self):
        booking = self._create_booking()
        driver = self._add_driver(booking)
        self.assertFalse(booking.driver_warning)
        driver.birth_date = '2010-01-01'
        self.assertTrue(booking.driver_warning)
        driver.write({'birth_date': '1990-05-02', 'licence_expiry': '2030-03-05'})
        self.assertTrue(booking.driver_warning)
        driver.write({'licence_expiry': '2035-01-01', 'licence_date': '2029-01-01'})
        self.assertTrue(booking.driver_warning)

    def test_known_driver_is_filled_in(self):
        self._add_driver(self._create_booking())
        person = self.env['myndaris.rental.person'].new({'document_number': "12345678 z"})
        person._onchange_document_number()
        self.assertEqual(person.surname1, "Prats")
        self.assertEqual(person.licence_support, "AB123")

    def test_full_card_number_is_refused(self):
        booking = self._create_booking()
        for number in ("4111 1111 1111 1111", "4111-1111-1111-1111", "4111.1111.1111.1111",
                       "4111/1111/1111/1111", "4111 - 1111 - 1111 - 1111", "4111111111111111 12/29",
                       "MC5555555555554444"):
            with self.subTest(number=number), self.assertRaises(ValidationError):
                booking.payment_reference = f"Card {number}"
        for reference in ("Visa 1111", "ES80 6907 3662 5851 7812 8657", "ES8069073662585178128657",
                          "BE68 5390 0754 7034", "Operation 2026123100000001"):
            booking.payment_reference = reference

    def test_communications(self):
        with freeze_time('2030-03-01 10:00:00'):
            booking = self._create_booking(user_id=self.identity_user.id)
            booking.action_book()
            line = booking.communication_ids
            self.assertEqual(line.kind, 'booking')
            self.assertEqual(line.due_at, fields.Datetime.now() + timedelta(hours=24))
            self.env['myndaris.rental.communication']._cron_warn_deadlines()
            self.assertFalse(line.activity_id, "The deadline is not close yet")
        with freeze_time('2030-03-02 05:00:00'):
            line.invalidate_recordset(['state'])
            self.assertEqual(line.state, 'urgent')
            self.env['myndaris.rental.communication']._cron_warn_deadlines()
            self.assertEqual(line.activity_id.user_id, self.identity_user)
            activity = line.activity_id
            line.action_mark_done()
            self.assertEqual(line.state, 'done')
            self.assertFalse(activity.exists())
        booking.action_cancel()
        self.assertEqual(sorted(booking.communication_ids.mapped('kind')), ['booking', 'cancellation'])

    def test_no_register_outside_spain(self):
        self.company.myndaris_rental_spain = False
        booking = self._create_booking()
        booking.action_book()
        self.assertFalse(booking.communication_ids)

    def test_export(self):
        booking = self._create_booking()
        self._add_driver(booking, first_name="=Rosa")
        self._add_driver(booking, role='additional', first_name="Pau", document_number="00000000T")
        booking.action_book()
        export = self.env['myndaris.rental.register.export'].create({
            'date_from': '2030-03-04', 'date_to': '2030-03-04'})
        self.assertEqual(export.action_export()['url'], f'/myndaris_vehicle_rental/register/{export.id}')
        rows = list(csv.reader(io.StringIO(export._get_csv().decode('utf-8-sig')), delimiter=';'))
        rows = [rows[0], *(row for row in rows[1:] if booking.name in row)]
        self.assertEqual(len(rows), 4, "The header, the customer and two drivers")
        self.assertEqual({len(row) for row in rows}, {len(rows[0])})
        self.assertIn("'=Rosa", rows[1], "A spreadsheet must not run it as a formula")
        self.assertIn("00000000T", rows[3])
        export.write({'date_from': '2031-01-01', 'date_to': '2031-01-02'})
        with self.assertRaises(UserError):
            export.action_export()

    def test_personal_data_is_deleted_after_three_years(self):
        booking = self._create_booking()
        self._add_driver(booking)
        booking.action_book()
        booking.write({'signature': binary_value(make_image()), 'payment_holder': "Rosa Prats"})
        booking.photo_out_ids = self.env['ir.attachment'].create({
            'name': "front.png", 'raw': make_image(), 'res_model': booking._name, 'res_id': 0})
        booking.action_sign_on_paper()
        self._hand_over(booking)
        self._bring_back(booking)
        booking.communication_ids.action_mark_done()
        delete = self.env['myndaris.rental.booking']._cron_delete_personal_data
        with freeze_time('2033-03-06'):
            delete()
            self.assertTrue(booking.person_ids)
            with self.assertRaises(UserError):
                booking.unlink()
        with freeze_time('2033-03-08'):
            delete()
        self.assertFalse(booking.person_ids)
        self.assertFalse(booking.photo_out_ids)
        self.assertFalse(booking.payment_holder)
        self.assertTrue(booking.data_deleted_on)
        self.assertEqual(booking.amount_untaxed, 150, "The rental itself stays")

    def test_spanish_retention_is_at_least_three_years(self):
        with self.assertRaises(ValidationError):
            self.company.myndaris_rental_retention_years = 2
        self.company.write({'myndaris_rental_spain': False, 'myndaris_rental_retention_years': 1})

    def test_forgotten_enquiry_loses_its_data(self):
        booking = self._create_booking()
        self._add_driver(booking)
        with freeze_time(START + timedelta(days=100)):
            self.env['myndaris.rental.booking']._cron_delete_personal_data()
        self.assertFalse(booking.person_ids)

    def test_reopened_rental_stays_in_the_register(self):
        booking = self._create_booking()
        self._add_driver(booking)
        booking.action_book()
        booking.communication_ids.action_mark_done()
        booking.action_cancel()
        booking.action_draft()
        delete = self.env['myndaris.rental.booking']._cron_delete_personal_data
        with freeze_time(START + timedelta(days=100)):
            delete()
        self.assertTrue(booking.person_ids)
        with freeze_time('2033-03-08'):
            delete()
        self.assertFalse(booking.person_ids)

    def test_only_one_main_driver(self):
        booking = self._create_booking()
        booking.action_add_customer_as_driver()
        self.assertEqual(booking.person_ids.surname1, "Prats")
        with self.assertRaises(ValidationError):
            self._add_driver(booking)
        self._add_driver(booking, role='additional')

    def test_customer_who_does_not_drive(self):
        company = self.env['res.partner'].create({
            'name': "Sol Bakery Ltd", 'is_company': True, 'vat': "ESB00000000"})
        booking = self._create_booking(partner_id=company.id)
        self.assertTrue(booking.partner_is_company)
        with self.assertRaises(UserError):
            booking.action_add_customer_as_driver()
        self._add_driver(booking)
        self.assertFalse(booking._get_renter())
        # A person can have a tax ID too.
        person = self.env['res.partner'].create({
            'name': "Rosa Prats", 'is_company': True, 'vat': "ES12345678Z"})
        booking = self._create_booking(partner_id=person.id, start=START + timedelta(days=9))
        self.assertFalse(booking.partner_is_company)
        driver = self._add_driver(booking)
        self.assertEqual(booking._get_renter(), driver)
        # The contract never names a driver who is somebody else as the customer.
        booking.partner_id = self.env['res.partner'].create({'name': "Marc Soler"})
        self.assertFalse(booking._get_renter())
        self.assertIn("Customer", booking.register_missing)
        renter = self._add_driver(booking, role='renter', first_name="Marc", surname1="Soler")
        self.assertEqual(booking._get_renter(), renter)
        self.assertNotIn("Customer", booking.register_missing)

    def test_export_of_the_selected_companies(self):
        other = self.env['res.company'].create({'name': "Other Rental"})
        self.vehicle.company_id = False
        own, foreign = self._create_booking(), self._create_booking(
            start=START + timedelta(days=9), company_id=other.id)
        (own | foreign).action_book()
        values = {'date_from': '2030-03-04', 'date_to': '2030-03-31'}
        Export = self.env['myndaris.rental.register.export']
        export = Export.with_context(allowed_company_ids=self.company.ids).create(values)
        both = Export.with_context(allowed_company_ids=(self.company | other).ids)
        self.assertEqual(export.with_env(both.env)._get_bookings() & (own | foreign), own)
        self.assertEqual(both.create(values)._get_bookings() & (own | foreign), own | foreign)
