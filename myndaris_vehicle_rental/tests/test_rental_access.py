from unittest.mock import patch

from odoo.exceptions import AccessError
from odoo.fields import Command
from odoo.tests import HttpCase, new_test_user, tagged

from .common import START, RentalCommon, binary_value, make_image


@tagged('post_install', '-at_install')
class TestRentalAccess(RentalCommon):

    def test_front_desk_without_identity_data(self):
        booking = self._create_booking()
        self._add_driver(booking, birth_date='2012-01-01')
        desk = booking.with_user(self.desk_user)
        self.assertEqual(desk.driver_count, 1)
        self.assertTrue(desk.driver_warning)
        self.assertNotIn("Rosa", desk.driver_warning)
        for name in ('person_ids', 'signature', 'payment_reference', 'signed_contract', 'register_missing'):
            with self.assertRaises(AccessError):
                desk.read([name])
        for model in ('myndaris.rental.person', 'myndaris.rental.communication'):
            with self.assertRaises(AccessError):
                self.env[model].with_user(self.desk_user).search([])

    def test_front_desk_does_the_whole_rental(self):
        booking = self.env['myndaris.rental.booking'].with_user(self.desk_user).create({
            'partner_id': self.partner.id, 'vehicle_id': self.vehicle.id, 'date_start': START,
            'date_end': START.replace(day=6), 'pickup_location_id': self.location.id,
            'return_location_id': self.location.id})
        self._hand_over(booking)
        booking.action_deposit_held()
        self._bring_back(booking, fuel='7')
        booking.action_deposit_return()
        booking.action_confirm_deposit_return()
        self.assertEqual(booking.state, 'returned')
        self.assertEqual(booking.amount_untaxed, 112)
        self.assertEqual(len(booking.sudo().communication_ids), 2)
        self.env['myndaris.rental.booking'].with_user(self.desk_user).get_planning('2030-03-04', 7)
        with self.assertRaises(AccessError):
            self.rate.with_user(self.desk_user).price_day = 1

    def test_signed_contract_is_sent_out_of_the_chatter(self):
        booking = self._create_booking()
        self._add_driver(booking)
        booking.action_book()
        booking.write({'signature': binary_value(make_image()), 'signed_by': "Rosa Prats"})
        Booking = type(booking)
        with patch.object(Booking, '_get_contract_pdf', lambda self: b'%PDF-1.4 test'):
            booking.action_sign()
        self.assertEqual(booking._get_signed_contract_bytes(), b'%PDF-1.4 test')
        before = self.env['mail.mail'].search([])
        booking.with_user(self.identity_user).action_send_contract()
        mail = self.env['mail.mail'].search([]) - before
        self.assertEqual(len(mail), 1)
        self.assertEqual(mail.attachment_ids.raw.content, b'%PDF-1.4 test')
        self.assertFalse(mail.res_id)
        self.assertFalse(booking.message_ids.attachment_ids)

    def test_fleet_officer_sees_the_vehicles(self):
        user = new_test_user(
            self.env, login='rental_officer',
            groups='myndaris_vehicle_rental.group_user,fleet.fleet_group_user',
            company_id=self.company.id, company_ids=[Command.set(self.company.ids)])
        self._hand_over(self._create_booking())
        self.env.invalidate_all()
        vehicles = self.env['fleet.vehicle'].with_user(user).search([('myndaris_rental_ok', '=', True)])
        self.assertIn(self.vehicle, vehicles)
        self.assertEqual(self.vehicle.with_user(user).odometer, 10000)

    def test_other_company(self):
        other = self.env['res.company'].create({'name': "Other Rental"})
        self.vehicle.company_id = False
        booking = self._create_booking(company_id=other.id)
        with self.assertRaises(AccessError):
            booking.with_user(self.desk_user).read(['name'])


@tagged('post_install', '-at_install')
class TestRentalHttp(RentalCommon, HttpCase):

    def test_register_download(self):
        booking = self._create_booking()
        self._add_driver(booking)
        booking.action_book()
        other = self.env['res.company'].create({'name': "Other Rental"})
        self.identity_user.company_ids = [Command.link(other.id)]
        self.other_vehicle.company_id = False
        foreign = self._create_booking(vehicle_id=self.other_vehicle.id, company_id=other.id)
        foreign.action_book()
        self.identity_user.password = self.desk_user.password = 'a-long-test-password'
        export = self.env['myndaris.rental.register.export'].with_user(self.identity_user).with_context(
            allowed_company_ids=self.company.ids).create({
            'date_from': '2030-03-04', 'date_to': '2030-03-04'})
        url = f'/myndaris_vehicle_rental/register/{export.id}'
        self.authenticate('rental_identity', 'a-long-test-password')
        response = self.url_open(url)
        self.assertEqual(response.status_code, 200)
        self.assertIn("12345678Z", response.text)
        self.assertEqual(response.headers['Cache-Control'], 'no-store')
        self.assertNotIn(foreign.name, response.text, "The export is of the company that was selected")
        self.authenticate('rental_desk', 'a-long-test-password')
        self.assertNotIn("12345678Z", self.url_open(url).text)

    def test_documents(self):
        booking = self._create_booking()
        self._add_driver(booking)
        self._hand_over(booking)
        booking.photo_out_ids = self.env['ir.attachment'].create({
            'name': "front.png", 'raw': make_image(), 'res_model': booking._name, 'res_id': 0})
        self._bring_back(booking, odometer=11000)
        Report = self.env['ir.actions.report']
        contract = Report._render_qweb_html(
            'myndaris_vehicle_rental.action_report_rental_contract', booking.ids)[0].decode()
        receipt = Report._render_qweb_html(
            'myndaris_vehicle_rental.action_report_rental_return', booking.ids)[0].decode()
        self.assertIn("12345678Z", contract)
        self.assertIn("TEST 001", receipt)
        self.assertNotIn("12345678Z", receipt)
