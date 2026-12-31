from datetime import timedelta

from psycopg2 import IntegrityError

from odoo import fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import WorkshopCommon


@tagged('post_install', '-at_install')
class TestWorkshopVehicle(WorkshopCommon):

    def _mails(self, vehicle=None):
        return self.env['mail.mail'].sudo().search([
            ('model', '=', 'myndaris.workshop.vehicle'), ('res_id', '=', (vehicle or self.vehicle).id)])

    def test_plate_search(self):
        """A plate is found however it is typed."""
        self.assertEqual(self.vehicle.license_plate, "1234 BBB")
        self.assertEqual(self.vehicle.display_name, "1234 BBB · Norden Ibex")
        Vehicle = self.env['myndaris.workshop.vehicle']
        for text in ("1234 bbb", "1234bbb", "1234-BBB", "bbb", "workshop customer"):
            self.assertIn(self.vehicle.id, [v[0] for v in Vehicle.name_search(text)], text)
            self.assertIn(
                self.order, self.env['myndaris.workshop.order'].search([('display_name', 'ilike', text)]), text)
        self.assertFalse(Vehicle.name_search("9999 ZZZ"))

    def test_plate_unique(self):
        with self.assertRaises(ValidationError):
            self.env['myndaris.workshop.vehicle'].create({'license_plate': "1234-BBB"})
        with self.assertRaises(ValidationError):
            self.env['myndaris.workshop.vehicle'].create({'license_plate': "---"})
        # The same plate can be used again when the old vehicle is archived.
        self.vehicle.active = False
        self.assertTrue(self.env['myndaris.workshop.vehicle'].create({'license_plate': "1234-BBB"}))
        with self.assertRaises(ValidationError):
            self.vehicle.active = True

    def test_plate_unique_in_the_database(self):
        """Two users who create the same plate at the same time do not see each other."""
        other = self.env['myndaris.workshop.vehicle'].create({'license_plate': "5555 EEE"})
        self.env.flush_all()
        with self.assertRaises(IntegrityError), mute_logger('odoo.sql_db'):
            self.env.cr.execute(
                "UPDATE myndaris_workshop_vehicle SET plate_key = %s WHERE id = %s",
                (self.vehicle.plate_key, other.id))

    def test_plate_other_company(self):
        company = self.env['res.company'].create({'name': "Second Workshop"})
        self.assertTrue(self.env['myndaris.workshop.vehicle'].create(
            {'license_plate': "1234 BBB", 'company_id': company.id}))
        vehicles = self.env['myndaris.workshop.vehicle'].with_user(self.mechanic_user).search(
            [('plate_key', '=', '1234BBB')])
        self.assertEqual(vehicles, self.vehicle, "The vehicles of other companies are hidden")

    def test_vin(self):
        self.vehicle.vin = "vs-szzz 1kz9b000001"
        self.assertEqual(self.vehicle.vin, "VSSZZZ1KZ9B000001")
        with self.assertRaises(ValidationError):
            self.vehicle.vin = "VSSZZZ1KZ9BO00001"  # letter O
        with self.assertRaises(ValidationError):
            self.vehicle.vin = "VSSZZZ1KZ9B0000012"  # 18 characters

    def test_consent_belongs_to_owner(self):
        self.vehicle.reminder_consent = True
        self.assertTrue(self.vehicle.reminder_consent_date)
        token = self.vehicle._get_reminder_token()
        self.vehicle.partner_id = self.env['res.partner'].create({'name': "New Owner"})
        self.assertFalse(self.vehicle.reminder_consent)
        self.assertFalse(self.vehicle.reminder_consent_date)
        self.assertNotEqual(token, self.vehicle._get_reminder_token())

    def test_consent_only_from_owner(self):
        """Who brings the vehicle of another person cannot accept or refuse the reminders."""
        driver = self.env['res.partner'].create({'name': "Driver", 'email': 'driver@example.com'})
        order = self._create_order(partner_id=driver.id, reminder_consent=True)
        self.assertEqual(self.vehicle.partner_id, self.partner)
        self.assertFalse(order.customer_is_owner)
        self.assertFalse(self.vehicle.reminder_consent)

        self.order.reminder_consent = True
        self.assertTrue(self.vehicle.reminder_consent)
        self.env.invalidate_all()
        self.assertTrue(self.order.reminder_consent)
        self.assertFalse(order.reminder_consent, "The driver has not accepted anything")
        html = str(self.env['ir.actions.report']._render_qweb_html(
            'myndaris_workshop.report_workshop_receipt', order.ids)[0], 'utf-8')
        self.assertNotIn("I accept reminders", html)
        order.reminder_consent = False
        self.assertTrue(self.vehicle.reminder_consent)

    def test_reminders(self):
        Vehicle = self.env['myndaris.workshop.vehicle']
        today = fields.Date.today()
        self.vehicle.next_inspection_date = today + timedelta(days=10)
        Vehicle._cron_send_reminders()
        self.assertFalse(self._mails(), "No consent, no reminder")

        self.vehicle.reminder_consent = True
        Vehicle._cron_send_reminders()
        mail = self._mails()
        self.assertEqual(len(mail), 1)
        self.assertEqual(mail.recipient_ids, self.partner)
        self.assertIn(self.vehicle._get_reminder_url(), mail.body_html)
        Vehicle._cron_send_reminders()
        self.assertEqual(len(self._mails()), 1, "Only one reminder for each date")

        self.vehicle.next_inspection_date = today + timedelta(days=20)
        self.vehicle.next_service_date = today + timedelta(days=5)
        Vehicle._cron_send_reminders()
        self.assertEqual(len(self._mails()), 3, "A new date and another type of reminder")

    def test_reminders_not_sent(self):
        Vehicle = self.env['myndaris.workshop.vehicle']
        today = fields.Date.today()
        self.vehicle.reminder_consent = True
        for days in (-1, 31):  # already past, or too far away
            self.vehicle.next_inspection_date = today + timedelta(days=days)
            Vehicle._cron_send_reminders()
        self.vehicle.next_inspection_date = today
        self.company.myndaris_workshop_reminders = False
        Vehicle._cron_send_reminders()
        self.company.myndaris_workshop_reminders = True
        self.partner.email = False
        Vehicle._cron_send_reminders()
        self.assertFalse(self._mails())

    def test_access(self):
        vehicle = self.vehicle.with_user(self.mechanic_user)
        vehicle.odometer = 90000
        with self.assertRaises(AccessError):
            vehicle.unlink()
        with self.assertRaises(AccessError):
            self.service.with_user(self.mechanic_user).labour_hours = 3
        employee = self.env['res.users'].with_context(no_reset_password=True).create(
            {'name': "Employee", 'login': 'workshop_employee'})
        with self.assertRaises(AccessError):
            self.vehicle.with_user(employee).read(['license_plate'])
