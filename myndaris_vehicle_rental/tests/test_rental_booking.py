from datetime import timedelta
from unittest.mock import patch

from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.fields import Command
from odoo.tests import tagged

from .common import START, RentalCommon, binary_value, make_image


@tagged('post_install', '-at_install')
class TestRentalBooking(RentalCommon):

    def test_vehicle_cannot_be_booked_twice(self):
        first = self._create_booking()
        first.action_book()
        second = self._create_booking(start=first.date_end + timedelta(minutes=30))
        self.assertTrue(second.availability_warning)
        self.assertNotIn(self.vehicle, second.available_vehicle_ids)
        self.assertIn(self.other_vehicle, second.available_vehicle_ids)
        with self.assertRaises(ValidationError):
            second.action_book()
        second.write({
            'date_start': first.date_end + timedelta(minutes=60),
            'date_end': first.date_end + timedelta(days=1)})
        second.action_book()
        self.assertEqual(second.state, 'booked')

    def test_reference_has_the_year_of_the_user(self):
        values = {
            'partner_id': self.partner.id, 'vehicle_id': self.vehicle.id, 'date_start': START,
            'date_end': START + timedelta(days=1), 'pickup_location_id': self.location.id,
            'return_location_id': self.location.id}
        with freeze_time('2027-01-01 03:00:00'):
            for timezone, year in (('America/New_York', "/2026/"), ('Europe/Madrid', "/2027/")):
                booking = self.env['myndaris.rental.booking'].with_context(tz=timezone).create({**values})
                self.assertIn(year, booking.name)

    def test_out_of_service(self):
        booking = self._create_booking()
        block = {
            'vehicle_id': self.vehicle.id, 'reason': "Workshop", 'date_start': START,
            'date_end': START + timedelta(days=1)}
        self.env['myndaris.rental.block'].create(block)
        with self.assertRaises(ValidationError):
            booking.action_book()
        booking.vehicle_id = self.other_vehicle
        booking.action_book()
        with self.assertRaises(ValidationError):
            self.env['myndaris.rental.block'].create({**block, 'vehicle_id': self.other_vehicle.id})

    def test_check_out_and_return_with_charges(self):
        booking = self._create_booking()
        self._hand_over(booking)
        self.assertEqual(booking.state, 'out')
        self.vehicle.invalidate_recordset(['odometer'])
        self.assertEqual(self.vehicle.odometer, 10000)
        booking.damage_in_ids = [Command.create({
            'found': 'in', 'position': 'rear', 'kind': 'scratch', 'amount': 80})]
        self._bring_back(
            booking, odometer=10700, fuel='6', date=booking.date_end + timedelta(hours=2, minutes=30))
        charges = {charge.kind: charge.amount for charge in booking.charge_ids}
        self.assertEqual(charges, {'km': 20, 'fuel': 24, 'late': 30, 'damage': 80})
        self.assertEqual(booking.amount_untaxed, 150 + 154)
        self.assertEqual(booking.km_driven, 700)
        self.vehicle.invalidate_recordset(['odometer'])
        self.assertEqual(self.vehicle.odometer, 10700)
        self.assertEqual(self.vehicle.myndaris_rental_damage_count, 1)
        with self.assertRaises(ValidationError):
            booking.odometer_in = 9000

    def test_delay_costs_at_most_the_price_of_a_day(self):
        booking = self._create_booking()
        self._hand_over(booking)
        self._bring_back(booking, date=booking.date_end + timedelta(hours=26))
        self.assertEqual(booking.charge_ids.amount, 50 + 20)

    def test_undo_the_return(self):
        booking = self._create_booking()
        self._hand_over(booking)
        self._bring_back(booking, fuel='4')
        self.env['myndaris.rental.charge'].create({
            'booking_id': booking.id, 'kind': 'other', 'name': "Cleaning", 'price_unit': 25})
        booking.action_step_back()
        self.assertEqual(booking.state, 'out')
        self.assertEqual(booking.charge_ids.mapped('kind'), ['other'], "The manual charges stay")

    def test_known_damages_are_not_charged_again(self):
        damage = self.env['myndaris.rental.damage'].create({
            'vehicle_id': self.vehicle.id, 'position': 'left', 'kind': 'dent', 'date': '2029-01-01'})
        booking = self._create_booking(date_out=START)
        self.assertEqual(booking.known_damage_ids, damage)
        with freeze_time('2029-06-01'):
            damage.repaired = True
        booking.invalidate_recordset()
        self.assertFalse(booking.known_damage_ids)

    @freeze_time('2030-03-04 08:00:00')
    def test_signed_contract_is_locked(self):
        booking = self._create_booking()
        booking.action_book()
        with self.assertRaises(UserError):
            booking.action_open_signature()
        driver = self._add_driver(booking)
        booking.action_open_signature()
        self.assertEqual(booking.signed_by, "Rosa Prats Vidal")
        with self.assertRaises(UserError):
            booking.action_sign()
        booking.signature = binary_value(make_image())
        booking.action_sign()
        self.assertEqual(booking.signed_on, fields.Datetime.now())
        for values in ({'rental_amount': 1}, {'date_end': START + timedelta(days=9)},
                       {'vehicle_id': self.other_vehicle.id}):
            with self.assertRaises(UserError):
                booking.write(values)
        with self.assertRaises(UserError):
            driver.unlink()
        driver.licence_support = "CD456"
        self.rate.price_day = 90
        self.assertEqual(booking.rental_amount, 150)
        booking.action_change_contract()
        self.assertFalse(booking.signature)
        self.assertFalse(booking.signed_contract)
        booking.rental_amount = 140

    def test_extension_is_charged_apart(self):
        booking = self._create_booking()
        self._hand_over(booking)
        booking.date_end = START + timedelta(days=5)
        self.assertEqual(booking.rental_amount, 150)
        self.assertEqual(booking.charge_ids.amount, 100)
        self.assertEqual(booking.km_included, 1000)
        booking.date_end = START + timedelta(days=4)
        self.assertEqual(booking.charge_ids.amount, 50)
        self.assertEqual(booking.km_included, 800)
        booking.date_end = START + timedelta(days=3)
        self.assertFalse(booking.charge_ids)

    def test_deposit(self):
        booking = self._create_booking()
        booking.action_book()
        with self.assertRaises(UserError):
            booking.action_deposit_return()
        booking.action_deposit_held()
        booking.action_deposit_return()
        self.assertEqual(booking.deposit_returned, 300)
        booking.deposit_returned = 220
        with self.assertRaises(UserError):
            booking.action_confirm_deposit_return()
        booking.deposit_note = "Scratch on the rear bumper"
        booking.action_confirm_deposit_return()
        self.assertEqual(booking.deposit_state, 'partial')

    def test_late_vehicle_is_not_available(self):
        with freeze_time('2030-03-04 09:00:00'):
            booking = self._create_booking(days=1)
            self._hand_over(booking)
        with freeze_time('2030-03-06 09:00:00'):
            self.env.invalidate_all()
            self.assertTrue(booking.is_late)
            self.assertEqual(self.vehicle.myndaris_rental_status, 'late')
            other = self._create_booking(start=START + timedelta(days=2))
            self.assertTrue(other.availability_warning)

    @freeze_time('2030-03-05 10:00:00')
    def test_planning(self):
        booking = self._create_booking()
        booking.action_book()
        draft = self._create_booking(start=START + timedelta(days=1))
        self._create_booking(vehicle_id=self.other_vehicle.id).action_cancel()
        planning = self.env['myndaris.rental.booking'].get_planning('2030-03-04', 7)
        self.assertEqual(len(planning['days']), 7)
        self.assertTrue(planning['days'][1]['is_today'])
        row = next(row for row in planning['rows'] if row['id'] == self.vehicle.id)
        self.assertEqual([bar['id'] for bar in row['bars']], [booking.id, draft.id])
        self.assertEqual([bar['lane'] for bar in row['bars']], [0, 1], "They share dates")
        self.assertAlmostEqual(row['bars'][0]['left'], 9 / 24 / 7 * 100, places=2)
        other = next(row for row in planning['rows'] if row['id'] == self.other_vehicle.id)
        self.assertFalse(other['bars'])
        self.assertEqual(other['status'], 'free')
        for counter in planning['counters']:
            if counter['model']:
                self.assertEqual(
                    counter['count'], self.env[counter['model']].search_count(counter['domain']))

    def test_photos_must_be_images(self):
        booking = self._create_booking()
        values = {'res_model': booking._name, 'res_id': 0}
        photo, script = self.env['ir.attachment'].create([
            {'name': "front.png", 'raw': make_image(), **values},
            {'name': "bad.html", 'raw': b"<script>alert(1)</script>", 'mimetype': 'text/html', **values},
        ])
        booking.photo_out_ids = photo
        self.assertEqual(photo.res_id, booking.id)
        with self.assertRaises(UserError):
            booking.photo_out_ids = photo + script
        booking.photo_out_ids = False
        self.assertFalse(photo.exists())

    def test_two_people_cannot_confirm_the_same_vehicle_at_once(self):
        """Both write the row of the vehicle, so the database makes the second one start again."""
        def get_row_version():
            self.env.cr.execute("SELECT ctid FROM fleet_vehicle WHERE id = %s", [self.vehicle.id])
            return self.env.cr.fetchone()[0]

        booking = self._create_booking()
        self.env.flush_all()
        version = get_row_version()
        booking.action_book()
        self.assertNotEqual(get_row_version(), version)
        version = get_row_version()
        self.env['myndaris.rental.block'].create({
            'vehicle_id': self.vehicle.id, 'reason': "Workshop",
            'date_start': START - timedelta(days=9), 'date_end': START - timedelta(days=8)})
        self.assertNotEqual(get_row_version(), version)

    def test_nothing_is_rented_for_free_by_mistake(self):
        vehicle = self.env['fleet.vehicle'].create({
            'model_id': self.model.id, 'license_plate': "TEST 003"})
        with self.assertRaises(ValidationError):
            vehicle.myndaris_rental_ok = True
        with self.assertRaises(ValidationError):
            self.vehicle.myndaris_rental_rate_id = False
        booking = self._create_booking(rate_id=False)
        booking.rate_id = False
        with self.assertRaises(UserError):
            booking.action_book()
        booking.write({'rate_id': self.rate.id, 'rental_amount': 0})
        booking.action_book()
        self.assertEqual(booking.state, 'booked', "A courtesy vehicle has a rate and costs nothing")

    def test_manual_charges_stay(self):
        booking = self._create_booking()
        self._hand_over(booking)
        self.env['myndaris.rental.charge'].create([
            {'booking_id': booking.id, 'kind': kind, 'name': f"Manual {kind}", 'price_unit': 40}
            for kind in ('damage', 'fuel')])
        self._bring_back(booking, fuel='7')
        self.assertEqual(sorted(booking.charge_ids.mapped('amount')), [12, 40, 40])
        booking.action_update_return_charges()
        self.assertEqual(sorted(booking.charge_ids.mapped('amount')), [12, 40, 40])
        booking.action_step_back()
        self.assertEqual(booking.charge_ids.mapped('amount'), [40, 40])

    def test_extension_includes_the_extras(self):
        fixed = self.extra.copy({'name': "Chains", 'charge_by': 'rental', 'price': 20})
        booking = self._create_booking(extra_ids=[
            Command.create({'kind': 'extra', 'extra_id': self.extra.id, 'quantity': 2}),
            Command.create({'kind': 'extra', 'extra_id': fixed.id})])
        self._hand_over(booking)
        booking.date_end = START + timedelta(days=5)
        self.assertEqual(sorted(booking.charge_ids.mapped('amount')), [20, 100])
        booking.date_end = START + timedelta(days=14)
        extension = booking.charge_ids.filtered('extended_id')
        self.assertEqual(extension.amount, 70, "Ten days are charged at most, and three are paid")
        self.assertEqual((booking.charge_ids - extension).amount, 600 - 150)
        booking.date_end = START + timedelta(days=4)
        self.assertEqual(sorted(booking.charge_ids.mapped('amount')), [10, 50])
        self.assertEqual(booking.extra_ids.mapped('amount'), [30, 20])
        self._bring_back(booking, fuel='7')
        self.assertEqual(sorted(booking.charge_ids.mapped('amount')), [10, 12, 50])
        booking.action_step_back()
        self.assertEqual(sorted(booking.charge_ids.mapped('amount')), [10, 50])

    def test_signed_extras_are_locked(self):
        booking = self._create_booking(extra_ids=[Command.create({
            'kind': 'extra', 'extra_id': self.extra.id})])
        booking.action_book()
        booking.action_sign_on_paper()
        line = {'booking_id': booking.id, 'kind': 'extra', 'extra_id': self.extra.id}
        with self.assertRaises(UserError):
            self.env['myndaris.rental.charge'].create(line)
        with self.assertRaises(UserError):
            booking.extra_ids.quantity = 5
        with self.assertRaises(UserError):
            booking.extra_ids.unlink()
        self.env['myndaris.rental.charge'].create({**line, 'kind': 'other', 'extra_id': False, 'name': "Fine"})
        booking.action_change_contract()
        booking.extra_ids.quantity = 5
        self.assertEqual(booking.extra_ids.amount, 75)

    def test_copy_keeps_the_names_of_the_extras(self):
        booking = self._create_booking(extra_ids=[Command.create({
            'kind': 'extra', 'extra_id': self.extra.id})])
        self.assertEqual(booking.copy().extra_ids.name, "Test Seat")

    def test_deposit_of_a_cancelled_rental(self):
        booking = self._create_booking()
        booking.action_book()
        booking.action_deposit_held()
        booking.action_cancel()
        planning = self.env['myndaris.rental.booking'].get_planning('2030-03-04', 7)
        counter = next(counter for counter in planning['counters'] if counter['key'] == 'deposits')
        self.assertIn(booking, self.env['myndaris.rental.booking'].search(counter['domain']))
        with self.assertRaises(UserError):
            booking.unlink()
        booking.action_deposit_return()
        booking.action_confirm_deposit_return()
        self.assertEqual(booking.deposit_state, 'returned')

    def test_received_deposit_does_not_change(self):
        self.other_vehicle.myndaris_rental_rate_id = self.rate.copy({'name': "SUV", 'deposit': 700})
        booking = self._create_booking()
        booking.vehicle_id = self.other_vehicle
        self.assertEqual(booking.deposit_amount, 700)
        booking.vehicle_id = self.vehicle
        booking.action_book()
        booking.action_deposit_held()
        booking.vehicle_id = self.other_vehicle
        self.assertEqual(booking.deposit_amount, 300)
        self.assertEqual(booking.rate_deposit, 700)

    def test_signed_copy_can_be_made_later(self):
        booking = self._create_booking()
        self._add_driver(booking)
        booking.action_book()
        booking.write({'signature': binary_value(make_image()), 'signed_by': "Rosa Prats"})
        with patch.object(type(booking), '_get_contract_pdf', lambda self: None):
            booking.action_sign()
            self.assertTrue(booking.signed_copy_missing)
            with self.assertRaises(UserError):
                booking.action_store_signed_contract()
        with patch.object(type(booking), '_get_contract_pdf', lambda self: b'%PDF-1.4 test'):
            booking.action_store_signed_contract()
        self.assertFalse(booking.signed_copy_missing)

    def test_documents_in_the_language_of_the_customer(self):
        self.env['res.lang']._activate_lang('es_ES')
        self.extra.with_context(lang='es_ES').name = "Silla de prueba"
        self.partner.lang = 'es_ES'
        booking = self._create_booking(extra_ids=[Command.create({
            'kind': 'extra', 'extra_id': self.extra.id})])
        self.assertEqual(booking.extra_ids.name, "Test Seat")
        spanish = booking._in_customer_lang()
        lines = spanish._get_contract_lines()
        self.assertEqual(lines[0][1], self.rate.with_context(lang='es_ES')._get_price(
            3, START.date(), self.company)[1])
        self.assertEqual(lines[1][0], "Silla de prueba")
        booking.rental_amount = 140
        self.assertFalse(spanish._get_contract_lines()[0][1], "The agreed price is not the one of the rate")
        self._hand_over(booking)
        booking.date_end = START + timedelta(days=4)
        self.assertTrue(booking.charge_ids.filtered(lambda charge: "Silla de prueba" in charge.name))
        self._bring_back(booking, fuel='7')
        charge = booking.charge_ids.filtered(lambda charge: charge.kind == 'fuel')
        self.assertEqual(charge.name, spanish._get_return_charges()[0]['name'])

    def test_company_of_the_rental(self):
        other = self.env['res.company'].create({
            'name': "Other Rental", 'street': "Harbour 7", 'city': "Porto"})
        self.env['myndaris.rental.season'].create({
            'name': "High", 'date_from': '2030-01-01', 'date_to': '2030-12-31', 'percentage': 10,
            'company_id': other.id})
        office = self.env['myndaris.rental.location'].create({'name': "Office"})
        self.vehicle.company_id = False
        booking = self._create_booking(
            company_id=other.id, pickup_location_id=office.id, return_location_id=office.id)
        self.assertEqual(booking.rental_amount, 165)
        self.assertEqual(self._create_booking().rental_amount, 150)
        self.assertEqual(office._get_address_text(booking.company_id), "Office, Harbour 7, Porto")
