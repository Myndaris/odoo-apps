import struct
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from odoo.addons.myndaris_qr_report.models.problem_report import clean_photo, open_photo
from odoo.addons.myndaris_qr_report.models.report_point import (
    MAX_NETWORK_POINT_HOUR, MAX_VISITOR_POINT_HOUR, MAX_VISITOR_WRONG_FILES_HOUR, _is_local)
from odoo.addons.myndaris_qr_report.tests.common import QrReportCommon, make_double_photo, make_photo


@tagged('post_install', '-at_install')
class TestReportPoint(QrReportCommon):

    def test_request_of_the_equipment(self):
        report = self.report(self.broken, details="It makes a click and stops")
        request = report.request_id
        self.assertEqual(request.name, "Coffee machine, 2nd floor: Does not work")
        self.assertEqual(request.equipment_id, self.equipment)
        self.assertEqual(request.maintenance_team_id, self.team)
        self.assertEqual(request.priority, '2')
        self.assertEqual(request.maintenance_type, 'corrective')
        self.assertFalse(request.owner_user_id)
        self.assertEqual(report.status, 'received')
        self.assertEqual(self.point.open_count, 1)

    def test_request_of_a_free_place(self):
        place = self.env['myndaris.qr.point'].create({'name': "Car park", 'kind_id': self.kind.id})
        self.assertTrue(place.maintenance_team_id)
        request = self.report(point=place, details="The barrier is open").request_id
        self.assertFalse(request.equipment_id)
        self.assertEqual(request.name, "Car park: Another problem")

    def test_team_is_told_without_the_text_of_the_visitor(self):
        request = self.report(self.broken, details="Secret text", contact_name="Visitor").request_id
        self.assertIn(self.technician.partner_id, request.message_partner_ids)
        message = request.message_ids.filtered(lambda message: self.technician.partner_id in message.notified_partner_ids)
        self.assertEqual(len(message), 1)
        self.assertEqual(message.author_id, self.env.ref('base.partner_root'))
        for message in request.message_ids:
            self.assertNotIn("Secret text", message.body)
            self.assertNotIn("Visitor", message.body)

    def test_same_problem_joins_the_open_request(self):
        first = self.report(self.broken)
        second = self.report(self.broken)
        other_option = self.report(self.dirty)
        other = self.report(details="Something else")
        self.assertEqual(second.request_id, first.request_id)
        self.assertTrue(second.me_too)
        self.assertFalse(first.me_too)
        self.assertEqual(first.request_id.myndaris_qr_report_count, 2)
        self.assertEqual(len((first + other_option + other).request_id), 3)
        self.finish(first.request_id)
        again = self.report(self.broken)
        self.assertNotEqual(again.request_id, first.request_id)
        self.assertFalse(again.me_too)

    def test_team_is_told_again_when_there_is_news(self):
        first = self.report(self.broken)
        request, partner = first.request_id, self.technician.partner_id

        def count():
            return len(request.message_ids.filtered(lambda message: partner in message.notified_partner_ids))

        self.assertEqual(count(), 1)
        self.report(self.broken, contact_name="Ann")
        self.assertEqual(count(), 1, "One more person is not news")
        joined = self.report(self.broken, details="Somebody is trapped inside")
        self.assertEqual(joined.request_id, request)
        self.assertEqual(count(), 2)
        self.report(self.broken, contact_phone="600 000 000")
        self.assertEqual(count(), 3)
        self.assertNotIn("trapped", "".join(request.message_ids.mapped('body')))

    def test_same_form_sent_twice(self):
        first = self.report(self.broken, submission_key='same')
        self.assertEqual(self.report(self.broken, submission_key='same'), first)
        self.assertEqual(self.point.report_count, 1)

    def test_status_and_statistics(self):
        report = self.report(self.broken)
        joined = self.report(self.broken)
        self.start(report.request_id)
        self.assertEqual((report + joined).mapped('status'), ['in_progress', 'in_progress'])
        self.assertFalse(report.closed_on)
        self.assertEqual((self.point.report_count, self.point.open_count), (2, 1), "One problem, two people")
        self.env.cr.execute(
            "UPDATE myndaris_qr_report SET create_date = create_date - interval '5 hours' WHERE id = %s", [report.id])
        report.invalidate_recordset(['create_date'])
        self.finish(report.request_id)
        self.assertEqual(report.status, 'solved')
        self.assertAlmostEqual(report.hours_to_solve, 5, delta=0.1)
        self.assertEqual(joined.hours_to_solve, 0, "Only the first report counts for the average")
        self.point.invalidate_recordset()
        self.assertAlmostEqual(self.point.average_hours, 5, delta=0.1)
        self.assertEqual((self.point.report_count, self.point.open_count), (2, 0))
        self.start(report.request_id)
        self.assertEqual(report.status, 'in_progress')
        self.assertFalse(report.closed_on)

    def test_cancelled_request(self):
        report = self.report(self.broken, contact_email='visitor@example.com')
        report.request_id.cancel_equipment_request()
        self.assertEqual(report.status, 'closed')
        self.assertFalse(report.mail_sent_on)

    def test_scrapped_equipment_is_not_solved(self):
        report = self.report(self.broken, contact_email='visitor@example.com')
        self.scrap(report.request_id)
        self.assertEqual(report.status, 'closed')
        self.assertTrue(report.closed_on)
        self.assertFalse(report.mail_sent_on)
        self.assertEqual(report.hours_to_solve, 0)
        self.assertEqual(self.point.average_hours, 0)
        self.assertNotEqual(self.report(self.broken).request_id, report.request_id)
        # The company can decide otherwise for each stage.
        self.env.ref('maintenance.stage_4').myndaris_qr_result = 'solved'
        self.assertEqual(report.status, 'solved')

    def test_repaired_without_the_done_status(self):
        report = self.report(self.broken)
        request = report.request_id
        self.assertFalse(request.myndaris_qr_is_unfinished)
        request.stage_id = self.env.ref('maintenance.stage_3')
        self.assertEqual(report.status, 'in_progress')
        self.assertTrue(request.myndaris_qr_is_unfinished)
        self.assertFalse(self.point._get_reported_options())
        again = self.report(self.broken)
        self.assertFalse(again.me_too)
        self.assertNotEqual(again.request_id, request, "A new failure is a new request, and the team is told")
        request.state = 'done'
        self.assertFalse(request.myndaris_qr_is_unfinished)
        self.assertEqual(report.status, 'solved')

    def test_solved_email(self):
        report = self.report(
            self.broken, details="Buy cheap watches", contact_name="Spam Name", contact_email='visitor@example.com')
        without_email = self.report(self.broken, contact_phone="600 000 000")
        self.finish(report.request_id)
        mail = self.env['mail.mail'].sudo().search([('email_to', '=', 'visitor@example.com')])
        self.assertEqual(len(mail), 1)
        self.assertIn("Coffee machine, 2nd floor", mail.subject)
        self.assertIn(report._get_status_path(), mail.body_html)
        for text in ("Buy cheap watches", "Spam Name"):
            self.assertNotIn(text, mail.subject + mail.body_html)
        self.assertTrue(mail.auto_delete)
        self.assertTrue(report.mail_sent_on)
        self.assertFalse(without_email.mail_sent_on)
        self.start(report.request_id)
        self.finish(report.request_id)
        self.assertEqual(
            self.env['mail.mail'].sudo().search_count([('email_to', '=', 'visitor@example.com')]), 1, "Only one email")

    def test_limits(self):
        point = self.point.sudo()
        for __ in range(MAX_VISITOR_POINT_HOUR):
            self.assertFalse(point._get_refusal('visitor', 'wifi'))
            self.report(self.broken, visitor_hash='visitor', network_hash='wifi')
        self.assertEqual(point._get_refusal('visitor', 'wifi'), 'visitor')
        self.assertFalse(point._get_refusal('another', 'wifi'), "Other phones of the same Wi-Fi can go on")
        for __ in range(5):
            self.report(self.broken, visitor_hash='many', network_hash='home', contact_email='victim@example.com')
        self.assertEqual(point._get_refusal('another', 'home', 'victim@example.com'), 'email')
        for number in range(MAX_NETWORK_POINT_HOUR - MAX_VISITOR_POINT_HOUR):
            self.report(self.broken, visitor_hash=f'guest {number}', network_hash='wifi')
        self.assertEqual(point._get_refusal('another', 'wifi'), 'network')
        self.assertFalse(point._get_refusal('another', 'phone network'))
        with patch('odoo.addons.myndaris_qr_report.models.report_point.MAX_POINT_HOUR', 30):
            self.assertEqual(point._get_refusal('another', 'phone network'), 'place')
            point.action_new_code()
            self.assertFalse(point._get_refusal('another', 'phone network'), "A new code opens the place again")

    def test_limit_of_the_settings(self):
        place = self.point.copy({'name': "Another place"}).sudo()
        self.company.myndaris_qr_network_day = 3
        for number in range(3):
            self.assertFalse(place._get_refusal('new', 'wifi'))
            self.report(self.broken, visitor_hash=f'guest {number}', network_hash='wifi')
        self.assertEqual(place._get_refusal('new', 'wifi'), 'network', "The day counts for all the places")
        self.company.myndaris_qr_network_day = 10
        self.assertFalse(place._get_refusal('new', 'wifi'))
        with self.assertRaises(ValidationError):
            self.company.myndaris_qr_network_day = 0

    def test_limit_of_wrong_files(self):
        self.env['myndaris.qr.wrong.file'].create(
            [{'visitor_hash': 'visitor', 'network_hash': 'wifi'}] * MAX_VISITOR_WRONG_FILES_HOUR)
        self.assertEqual(self.point.sudo()._get_refusal('visitor', 'wifi'), 'visitor')
        self.assertFalse(self.point.sudo()._get_refusal('another', 'wifi'))

    def test_company_is_told_about_refusals(self):
        point = self.point.sudo()
        self.assertFalse(point.was_refused)
        with self.assertLogs('odoo.addons.myndaris_qr_report', 'WARNING') as log:
            for reason in ('visitor', 'visitor', 'network', 'visitor', 'network'):
                point._note_refusal(reason)
        self.assertEqual(len(log.output), 2, "Not once for each refused report")
        self.assertTrue(point.was_refused)
        self.assertEqual(point.refused_reason, 'network')
        point.refused_on = fields.Datetime.now() - timedelta(days=8)
        self.assertFalse(point.was_refused)

    def test_photos_of_any_phone(self):
        photo = make_photo((400, 200))
        self.assertEqual(open_photo(make_double_photo()).format, 'MPO')
        for data in (photo, make_double_photo()):
            self.assertTrue(clean_photo(open_photo(data)).startswith(b'\xff\xd8'))
        with patch('odoo.addons.myndaris_qr_report.models.problem_report.ImageOps.exif_transpose', side_effect=struct.error):
            self.assertTrue(clean_photo(open_photo(photo)), "Damaged data about the camera: the photo is still good")
        for data in (b'', b'text', make_photo(image_format='GIF'), make_photo((5100, 5000), image_format='PNG')):
            self.assertIsNone(open_photo(data))

    def test_old_personal_data_is_deleted(self):
        photo = make_photo()
        report = self.report(
            self.broken, details="Text", contact_name="Ann", contact_phone="600 000 000", visitor_hash='hash',
            network_hash='hash')
        report._add_photos([photo, photo])
        photos = report.photo_ids
        self.assertEqual(photos.mapped('res_model'), ['maintenance.request'] * 2)
        recent = self.report(self.dirty, contact_name="Bob")
        self.finish((report + recent).request_id)
        self.company.myndaris_qr_retention_days = 30
        report.closed_on = fields.Datetime.now() - timedelta(days=31)
        self.env['myndaris.qr.report']._cron_delete_personal_data()
        self.assertTrue(report.is_cleaned)
        self.assertFalse(photos.exists())
        self.assertFalse(any(report[field] for field in (
            'details', 'contact_name', 'contact_phone', 'visitor_hash', 'network_hash')))
        self.assertEqual(report.problem, "Does not work")
        self.assertEqual(recent.contact_name, "Bob")
        recent.closed_on = fields.Datetime.now() - timedelta(days=300)
        self.company.myndaris_qr_retention_days = 0
        self.env['myndaris.qr.report']._cron_delete_personal_data()
        self.assertEqual(recent.contact_name, "Bob", "With 0 days nothing is deleted")

    def test_visitors_are_forgotten_in_two_days(self):
        old = self.report(self.broken, network_hash='hash')
        new = self.report(self.broken, visitor_hash='hash', network_hash='hash')
        self.env.cr.execute(
            "UPDATE myndaris_qr_report SET create_date = create_date - interval '3 days' WHERE id = %s", [old.id])
        old.invalidate_recordset(['create_date'])
        self.env['myndaris.qr.report']._cron_delete_personal_data()
        self.assertFalse(old.network_hash)
        self.assertEqual((new.visitor_hash, new.network_hash), ('hash', 'hash'))

    def test_photos_are_deleted_with_the_report(self):
        report = self.report(self.broken)
        report._add_photos([make_photo()])
        photos = report.photo_ids
        report.with_user(self.manager).unlink()
        self.assertFalse(photos.exists())

    def test_access_rights(self):
        report = self.report(self.broken, contact_name="Ann")
        self.assertEqual(report.with_user(self.technician).contact_name, "Ann")
        self.assertEqual(report.with_user(self.manager).contact_name, "Ann")
        report.invalidate_recordset()
        with self.assertRaises(AccessError):
            report.with_user(self.stranger).check_access('read')
        with self.assertRaises(AccessError):
            report.with_user(self.technician).check_access('write')
        with self.assertRaises(AccessError):
            self.point.with_user(self.technician).check_access('write')
        # The technician does not need the rights of a manager to finish the work.
        self.finish(report.with_user(self.technician).request_id)
        self.assertEqual(report.status, 'solved')
        report.with_user(self.manager).action_delete_personal_data()
        self.assertFalse(report.contact_name)

    def test_companies(self):
        other = self.env['res.company'].create({'name': "Other Company"})
        team = self.env['maintenance.team'].create({'name': "Other team", 'company_id': other.id})
        place = self.env['myndaris.qr.point'].create(
            {'name': "Shared lift", 'kind_id': self.kind.id, 'company_id': other.id})
        self.assertEqual(place.maintenance_team_id, team)
        report = self.report(self.broken, point=place)
        self.assertEqual(report.request_id.company_id, other)
        self.assertEqual(report.company_id, other)
        for record in (place, report):
            with self.assertRaises(AccessError):
                record.with_user(self.manager).with_context(allowed_company_ids=self.company.ids).check_access('read')
        with self.assertRaises(UserError):
            place.maintenance_team_id = self.env['maintenance.team'].create(
                {'name': "Team of the first company", 'company_id': self.company.id})

    def test_codes(self):
        old = self.point.code
        self.assertEqual(len(old), 22)
        self.assertEqual(self.point._find_by_code(old), self.point)
        self.assertNotEqual(self.point.copy().code, old)
        self.point.action_new_code()
        self.assertFalse(self.point._find_by_code(old))
        self.assertFalse(self.point._find_by_code(None))
        self.point.active = False
        self.assertFalse(self.point._find_by_code(self.point.code))

    def test_opening(self):
        self.assertTrue(self.point._is_open())
        with self.assertRaises(ValidationError):
            self.point.opening = 'from'
        today = fields.Date.context_today(self.point)
        self.point.write({'opening': 'from', 'open_from': today + timedelta(days=1)})
        self.assertFalse(self.point._is_open())
        self.point.open_from = today
        self.assertTrue(self.point._is_open())
        self.point.opening = 'off'
        self.assertFalse(self.point._is_open())

    def test_address_warnings(self):
        for address in ('http://localhost:8069', 'http://192.168.1.20:8069', 'http://odoo:8069', 'https://erp.local'):
            self.assertTrue(_is_local(address), address)
        for address in ('https://www.example.com', 'https://8.8.8.8'):
            self.assertFalse(_is_local(address), address)
        website = self.env['website'].create({'name': "QR website", 'domain': 'https://qr.example.com'})
        self.point.website_id = website
        self.assertEqual(self.point.url, f'https://qr.example.com/issue/{self.point.code}')
        self.assertFalse(self.point.is_local)
        self.point.printed_url = self.point.url
        self.assertFalse(self.point.needs_reprint)
        website.domain = 'https://new.example.com'
        self.point.invalidate_recordset()
        self.assertTrue(self.point.needs_reprint)
        Point = self.env['myndaris.qr.point']
        self.assertIn(self.point, Point.search([('needs_reprint', '=', True)]))
        self.assertNotIn(self.point, Point.search([('needs_reprint', '=', False)]))

    def test_settings(self):
        company = self.company
        company.country_id = self.env.ref('base.es')
        self.assertEqual(self.point._get_emergency_text(), "In case of danger, call 112.")
        for country in (self.env.ref('base.us'), self.env['res.country']):
            company.country_id = country
            self.assertEqual(self.point._get_emergency_text(), "In case of danger, call the emergency services.")
        company.myndaris_qr_emergency_text = "Call reception"
        self.assertEqual(self.point._get_emergency_text(), "Call reception")
        company.myndaris_qr_emergency = False
        self.assertFalse(self.point._get_emergency_text())
        self.point.emergency_text = "Press the alarm button"
        self.assertEqual(self.point._get_emergency_text(), "Press the alarm button")
        for address in ('javascript:alert(1)', '//example.com', 'example.com'):
            with self.assertRaises(ValidationError):
                company.myndaris_qr_privacy_url = address
        company.myndaris_qr_privacy_url = '/privacy'
        with self.assertRaises(ValidationError):
            company.myndaris_qr_retention_days = -1
        company.primary_color = '#FFEE00'
        self.assertNotEqual(company._get_myndaris_qr_color(), '#FFEE00', "White text cannot be read on yellow")
        company.primary_color = '#1A5FB4'
        self.assertEqual(company._get_myndaris_qr_color(), '#1A5FB4')

    def test_records_in_use_are_not_deleted(self):
        self.report(self.broken)
        for record in (self.point, self.kind):
            with self.assertRaises(UserError), mute_logger('odoo.sql_db'):
                record.unlink()

    def test_company_without_a_team(self):
        other = self.env['res.company'].create({'name': "Other Company"})
        self.manager.company_ids = [(4, other.id)]
        self.env['maintenance.team'].search([('company_id', '=', False)]).company_id = self.company
        equipment = self.env['maintenance.equipment'].create({'name': "Oven", 'company_id': other.id, 'maintenance_team_id': False})
        Wizard = self.env['myndaris.qr.point.wizard'].with_user(self.manager).with_company(other)
        values = {'kind_id': self.kind.id, 'company_id': other.id}
        by_place = Wizard.create({**values, 'source': 'places', 'places': "Room 1"})
        by_equipment = Wizard.create({**values, 'source': 'equipment', 'equipment_ids': [(6, 0, equipment.ids)]})
        for wizard in (by_place, by_equipment):
            self.assertTrue(wizard.asks_team)
            with self.assertRaisesRegex(UserError, "Other Company has no maintenance team"):
                wizard.action_create_points()
        Team = self.env['maintenance.team']
        Team.create({'name': "First team", 'company_id': other.id})
        by_equipment.maintenance_team_id = Team.create({'name': "Kitchen team", 'company_id': other.id})
        for wizard in (by_place, by_equipment):
            wizard.action_create_points()
        self.assertEqual(equipment.myndaris_qr_point_ids.maintenance_team_id.name, "Kitchen team")

    def test_create_several(self):
        printer = self.env['maintenance.equipment'].create({'name': "Printer", 'serial_no': 'P-1'})
        Wizard = self.env['myndaris.qr.point.wizard'].with_user(self.manager)
        wizard = Wizard.create({
            'source': 'equipment', 'kind_id': self.kind.id, 'equipment_ids': [(6, 0, (printer + self.equipment).ids)]})
        self.assertEqual(wizard.repeated_count, 1)
        wizard.action_create_points()
        self.assertEqual(printer.myndaris_qr_point_ids.name, "Printer")
        self.assertEqual(self.equipment.myndaris_qr_point_ids, self.point)
        wizard = Wizard.create({
            'source': 'places', 'kind_id': self.kind.id, 'places': "Room 1\n\n  Room 2 \nRoom 1"})
        action = wizard.action_create_points()
        places = self.env['myndaris.qr.point'].search(action['domain'])
        self.assertEqual(places.mapped('name'), ["Room 1", "Room 2"])
        wizard.places = " "
        with self.assertRaises(UserError):
            wizard.action_create_points()
        action = printer.action_myndaris_qr_points()
        self.assertEqual(action['res_id'], printer.myndaris_qr_point_ids.id)
