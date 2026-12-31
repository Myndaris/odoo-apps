from datetime import timedelta

from dateutil.relativedelta import relativedelta
from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, new_test_user, tagged

from odoo.addons.myndaris_guest_register.tests.common import GuestRegisterCommon


@tagged('post_install', '-at_install')
class TestGuestRegister(GuestRegisterCommon):

    def _get_kinds(self, stay=None):
        return set((stay or self.stay).communication_ids.mapped('kind'))

    # === STAYS === #

    def test_new_stay_defaults(self):
        self.guest_property.write({'checkin_hour': 16.5, 'checkout_hour': 11, 'tz': 'Atlantic/Canary'})
        form = Form(self.env['myndaris.guest.stay'].with_user(self.user).with_context(
            default_property_id=self.guest_property.id))
        stay = form.save()
        checkin = self.guest_property._to_local(stay.checkin)
        checkout = self.guest_property._to_local(stay.checkout)
        self.assertEqual((checkin.hour, checkin.minute), (16, 30))
        self.assertEqual((checkout.hour, checkout.date() - checkin.date()), (11, timedelta(days=1)))
        self.assertTrue(stay.name.startswith("STAY"))
        self.assertGreaterEqual(len(stay.access_token), 40)
        self.assertEqual(stay.link_expires_at, stay.checkin + timedelta(days=1))
        self.assertIn(f"/guest-register/{stay.access_token}", stay.link_url)

    def test_duplicate_stay(self):
        """The copy is a new stay of the same contact, with the usual dates of the property."""
        self._add_traveller()
        self.guest_property.write({'checkin_hour': 17, 'checkout_hour': 10})
        stay = self.stay.with_user(self.user).copy()
        checkin = self.guest_property._to_local(stay.checkin)
        checkout = self.guest_property._to_local(stay.checkout)
        self.assertEqual(checkin.date(), self.guest_property._to_local(fields.Datetime.now()).date())
        self.assertEqual(checkout.date() - checkin.date(), timedelta(days=1))
        self.assertEqual((checkin.hour, checkout.hour), (17, 10))
        self.assertEqual((stay.contact_name, stay.state), ("Lucia Contact", 'waiting'))
        self.assertFalse(stay.traveller_ids)
        self.assertNotIn(self.stay.name, stay.name)
        self.assertNotEqual(stay.access_token, self.stay.access_token)

    def test_constraints(self):
        with self.assertRaises(ValidationError):
            self.stay.checkout = self.stay.checkin
        with self.assertRaises(ValidationError):
            self.stay.payment_reference = "Visa 4111 1111 1111 1111"
        self.stay.payment_reference = "Visa ending in 1111, ES91 2100 0418 4502 0005 1332"
        with self.assertRaises(ValidationError):
            self.guest_property.retention_months = 12
        self.guest_property.write({'activity_type': 'occasional', 'retention_months': 12})
        with self.assertRaises(ValidationError):
            self.guest_property.warning_hours = 24
        with self.assertRaises(ValidationError):
            self.guest_property.user_id = self.employee

    def test_complete_check_in(self):
        with self.assertRaises(UserError):
            self.stay.action_complete()
        traveller = self._add_traveller()
        with self.assertRaises(UserError):
            self.stay.action_complete()  # no signature
        traveller.signed_on_paper = True
        self.stay.guest_count = 1
        self.assertIn("payment", self.stay.pending_text)
        self.stay.payment_type = 'cash'
        self.assertFalse(self.stay.pending_text)
        self.stay.with_user(self.user).action_complete()
        self.assertEqual(self.stay.state, 'done')
        self.assertEqual(self.stay.completed_uid, self.user)
        # From now on the register cannot be changed.
        with self.assertRaises(UserError):
            traveller.first_name = "Other"
        with self.assertRaises(UserError):
            self._add_traveller()
        with self.assertRaises(UserError):
            traveller.unlink()
        with self.assertRaises(UserError):
            self.stay.checkin -= timedelta(days=1)
        with self.assertRaises(UserError):
            self.stay.unlink()
        with self.assertRaises(AccessError):
            self.stay.with_user(self.user).action_reopen()
        self.stay.with_user(self.manager).action_reopen()
        self.assertEqual(self.stay.state, 'review')
        traveller.first_name = "Other"

    def test_no_personal_data_in_chatter(self):
        self.stay.action_send_link()
        self.stay.message_ids.mail_ids.unlink()  # as when they are sent
        self._complete()
        self.stay.communication_ids[0]._mark_done(self.now, "REF-1")
        texts = " ".join(
            f"{message.body} {message.subject} {message.record_name}" for message in self.stay.message_ids)
        self.assertIn("REF-1", texts)
        for text in ("Lucia", "Anna", "Martin", 'guest@example.com', '12345678Z', self.stay.access_token):
            self.assertNotIn(text, texts)
        self.assertNotIn("Lucia", self.stay.display_name)

    # === COMMUNICATIONS === #

    def test_deadlines(self):
        """Article 6.3 of Royal Decree 933/2021: 24 hours from the booking and from the arrival."""
        self.assertEqual(self._get_kinds(), {'booking', 'arrival'})
        due = {line.kind: line.due_at for line in self.stay.communication_ids}
        self.assertEqual(due['booking'], self.stay.booked_at + timedelta(hours=24))
        self.assertEqual(due['arrival'], self.stay.checkin + timedelta(hours=24))
        self.assertEqual(self.stay.communication_state, 'todo')
        self.stay.communication_ids.filtered(lambda line: line.kind == 'booking')._mark_done(self.now, "")
        self.assertEqual(self.stay.communication_state, 'upcoming')

        self.stay.action_cancel()
        self.assertEqual(self._get_kinds(), {'booking', 'cancellation'})
        self.assertEqual(self.stay.next_due_at, self.stay.cancelled_at + timedelta(hours=24))
        self.stay.action_restore()
        self.assertEqual(self._get_kinds(), {'booking', 'arrival'})

    def test_only_arrivals(self):
        self.guest_property.track_booking = False
        self.assertEqual(self._get_kinds(), {'arrival'})
        self.stay.action_cancel()
        self.assertFalse(self.stay.communication_ids)

    def test_track_bookings_again(self):
        """Only what can still be communicated in time is added, not the old bookings as overdue."""
        month_ago = self.now - timedelta(days=30)
        done = self._complete(self.stay.copy({'booked_at': month_ago}))
        cancelled = self.stay.copy({'booked_at': month_ago})
        self.guest_property.track_booking = False
        for stay in self.stay + done + cancelled:
            self.assertEqual(self._get_kinds(stay), {'arrival'})
        cancelled.action_cancel()
        cancelled.cancelled_at = self.now - timedelta(days=10)
        self.guest_property.track_booking = True
        self.assertEqual(self._get_kinds(), {'booking', 'arrival'})
        self.assertEqual(self._get_kinds(done), {'arrival'})
        self.assertFalse(cancelled.communication_ids)

    def test_mark_as_communicated(self):
        lines = self.stay.communication_ids.with_user(self.user)
        wizard = self.env['myndaris.guest.communicate'].with_user(self.user).with_context(
            lines.action_mark_done()['context']).create({'reference': " LOT-7 "})
        self.assertEqual(wizard.communication_ids, lines)
        wizard.done_at = self.now + timedelta(days=1)
        with self.assertRaises(UserError):
            wizard.action_confirm()
        wizard.done_at = self.now
        wizard.action_confirm()
        self.assertEqual(set(lines.mapped('reference')), {"LOT-7"})
        self.assertEqual(self.stay.communication_state, 'done')
        lines[0].action_undo()
        self.assertFalse(lines[0].done_at)
        self.assertEqual(self.stay.next_due_at, lines[0].due_at)

    def test_warning_before_deadline(self):
        Communication = self.env['myndaris.guest.communication']
        line = self.stay.communication_ids.filtered(lambda line: line.kind == 'booking')
        Communication._cron_warn_deadlines()
        self.assertFalse(line.warned_at, "There are still 24 hours")
        with freeze_time(self.stay.booked_at + timedelta(hours=13)):
            Communication._cron_warn_deadlines()
            Communication._cron_warn_deadlines()
        self.assertTrue(line.warned_at)
        self.assertEqual(len(self.stay.activity_ids), 1, "Only one warning")
        self.assertEqual(self.stay.activity_ids.user_id, self.manager)
        self.assertNotIn("Lucia", f"{self.stay.activity_ids.summary} {self.stay.activity_ids.note}")
        line._mark_done(self.now, "")
        self.assertFalse(self.stay.activity_ids)

    def test_new_arrival_date_warns_again(self):
        line = self.stay.communication_ids.filtered(lambda line: line.kind == 'arrival')
        line._warn()
        self.assertTrue(self.stay.activity_ids)
        self.stay.write({
            'checkin': self.stay.checkin + timedelta(days=3), 'checkout': self.stay.checkout + timedelta(days=3)})
        self.assertFalse(self.stay.activity_ids)
        self.assertFalse(line.warned_at)

    # === PRIVATE LINK === #

    def test_send_link(self):
        self.stay.with_user(self.user).action_send_link()
        mail = self.env['mail.mail'].sudo().search([
            ('model', '=', self.stay._name), ('res_id', '=', self.stay.id)])
        self.assertEqual(len(mail), 1)
        self.assertEqual(mail.email_to, 'guest@example.com')
        self.assertTrue(mail.auto_delete)
        self.assertIn(self.stay.link_url, mail.body_html)
        self.assertTrue(self.stay.link_sent_at)

        old_token = self.stay.access_token
        self.stay.with_user(self.user).action_new_link()
        self.assertNotEqual(self.stay.access_token, old_token)
        self.assertFalse(self.stay._find_by_token(old_token))
        self.assertEqual(self.stay._find_by_token(self.stay.access_token), self.stay)

    def test_whatsapp(self):
        url = self.stay.with_user(self.user).action_whatsapp()['url']
        self.assertTrue(url.startswith("https://wa.me/34600000000?text="))
        self.assertIn(self.stay.access_token, url)
        self.stay.contact_phone = "+49 (0)30 1234567"
        self.assertIn("wa.me/49301234567?", self.stay.action_whatsapp()['url'])
        self.stay.contact_phone = "1234"
        with self.assertRaises(UserError):
            self.stay.action_whatsapp()

    def test_automatic_link_and_reminder(self):
        Stay = self.env['myndaris.guest.stay']
        Stay._cron_send_links()
        self.assertFalse(self.stay.link_sent_at, "It is off by default")
        self.guest_property.write({'auto_send_days': 1, 'auto_reminder': True})
        Stay._cron_send_links()
        self.assertFalse(self.stay.link_sent_at, "Two days left")
        self.guest_property.auto_send_days = 3
        Stay._cron_send_links()
        self.assertTrue(self.stay.link_sent_at)
        Stay._cron_send_links()
        self.assertFalse(self.stay.reminder_sent_at)
        with freeze_time(self.stay.checkin - timedelta(hours=20)):
            Stay._cron_send_links()
            sent_at = self.stay.reminder_sent_at
            self.assertTrue(sent_at)
        with freeze_time(self.stay.checkin - timedelta(hours=5)):
            Stay._cron_send_links()
        self.assertEqual(self.stay.reminder_sent_at, sent_at, "Only one reminder")

    # === RETENTION === #

    def test_retention(self):
        """Article 5.3: the register is kept for three years from the end of the stay."""
        self._complete()
        self.stay.traveller_ids.invalidate_recordset()
        end = self.guest_property._to_local(self.stay.checkout).date()
        self.assertEqual(self.stay.delete_on, end + relativedelta(years=3))
        Stay = self.env['myndaris.guest.stay']
        traveller = self.stay.traveller_ids
        stay_id = self.stay.id
        with freeze_time(self.stay.checkout + relativedelta(years=3)):
            Stay._cron_delete_expired()
            self.assertTrue(self.stay.exists())
        with freeze_time(self.stay.checkout + relativedelta(years=3, days=1)):
            Stay._cron_delete_expired()
        self.assertFalse(Stay.browse(stay_id).exists())
        self.assertFalse(traveller.exists())
        for model in ('mail.message', 'mail.activity'):
            field = 'model' if model == 'mail.message' else 'res_model'
            self.assertFalse(self.env[model].search_count([
                (field, '=', 'myndaris.guest.stay'), ('res_id', '=', stay_id)]))

    def test_retention_of_occasional_host(self):
        self.guest_property.write({'activity_type': 'occasional', 'retention_months': 1})
        self.stay.action_cancel()
        cancelled = self.guest_property._to_local(self.stay.cancelled_at).date()
        self.assertEqual(self.stay.delete_on, cancelled + relativedelta(months=1))

    # === ACCESS RIGHTS === #

    def test_access_rights(self):
        traveller = self._add_traveller()
        for record in (self.guest_property, self.stay, traveller, self.stay.communication_ids[0]):
            with self.subTest(model=record._name):
                with self.assertRaises(AccessError):
                    record.with_user(self.employee).check_access('read')
                record.with_user(self.user).check_access('read')
        with self.assertRaises(AccessError):
            self.guest_property.with_user(self.user).name = "Other"
        with self.assertRaises(AccessError):
            self.stay.with_user(self.user).unlink()
        with self.assertRaises(AccessError):
            self.env['myndaris.guest.book'].with_user(self.user).create({})
        book = self.env['myndaris.guest.book'].with_user(self.manager).create({})
        book.check_access('read')
        other_manager = new_test_user(
            self.env, login='guest_register_other', groups='myndaris_guest_register.group_manager')
        with self.assertRaises(AccessError):
            book.with_user(other_manager).check_access('read')
        self.stay.with_user(self.manager).unlink()

    def test_multi_company(self):
        company = self.env['res.company'].create({'name': "Other Company"})
        other = self.env['myndaris.guest.property'].create({
            'name': "Other House", 'company_id': company.id, 'partner_id': company.partner_id.id,
            'user_id': False})
        stay = self.stay.copy({'property_id': other.id})
        self.assertEqual(stay.company_id, company)
        with self.assertRaises(AccessError):
            stay.with_user(self.manager).check_access('read')
        self.assertNotIn(stay, self.env['myndaris.guest.stay'].with_user(self.manager).search([]))

    def test_holder_follows_the_company(self):
        company = self.env['res.company'].create({'name': "Other Company"})
        guest_property = self.env['myndaris.guest.property'].new({'company_id': company.id})
        guest_property.partner_id = self.env.company.partner_id
        guest_property._onchange_company_id()
        self.assertEqual(guest_property.partner_id, company.partner_id)
        owner = self.env['res.partner'].create({'name': "Owner"})
        guest_property.partner_id = owner
        guest_property._onchange_company_id()
        self.assertEqual(guest_property.partner_id, owner)

    # === REGISTER BOOK === #

    def test_register_book(self):
        waiting = self.stay.copy({'checkin': self.stay.checkin, 'checkout': self.stay.checkout})
        self._add_traveller(waiting, first_name="Waiting")
        self._complete()
        day = self.guest_property._to_local(self.stay.checkin).date()
        book = self.env['myndaris.guest.book'].with_user(self.manager).create({
            'date_from': day, 'date_to': day, 'property_ids': self.guest_property.ids})
        self.assertEqual(book._get_book(), [(self.guest_property, self.stay.traveller_ids)])
        content = book._get_csv().decode('utf-8-sig')
        self.assertIn("12345678Z;ABC123456", content)
        self.assertNotIn("Waiting", content)
        self.assertEqual(book.action_export()['url'], f'/myndaris_guest_register/book/{book.id}')
        book.write({'date_from': day + timedelta(days=1), 'date_to': day + timedelta(days=1)})
        with self.assertRaises(UserError):
            book.action_print()

    def test_csv_has_no_formulas(self):
        protect = self.env['myndaris.guest.book']._protect_cell
        self.assertEqual(protect("=1+1"), "'=1+1")
        self.assertEqual(protect("@SUM(A1)"), "'@SUM(A1)")
        self.assertEqual(protect("+34 600 000 000"), "+34 600 000 000")
        self.assertEqual(protect(False), "")

    def test_reports(self):
        """The documents have the data that Annex I of Royal Decree 933/2021 asks for."""
        self.stay.write({
            'booked_at': '2026-01-15 09:30:00',
            'payment_type': 'card',
            'payment_reference': "Visa ending in 1234",
            'payment_card_expiry': "08/2029",
            'payment_holder': "Maria Payer",
        })
        self._add_traveller(phone="910 000 000", signed_on_paper=True)
        self.stay.action_complete()
        booked_at = self.stay._get_timestamp_text(self.stay.booked_at)
        self.assertIn("15", booked_at)
        texts = (
            "12345678Z", "ABC123456", booked_at, "Visa ending in 1234", "08/2029", "Maria Payer",
            "910 000 000", "+34 600 000 000", 'anna@example.com')
        report = self.env['ir.actions.report']
        html, _type = report._render_qweb_html('myndaris_guest_register.report_guest_entry_form', self.stay.ids)
        for text in texts:
            self.assertIn(text, html.decode())
        day = fields.Date.today()
        book = self.env['myndaris.guest.book'].create({'date_from': day, 'date_to': day + timedelta(days=9)})
        html, _type = report._render_qweb_html('myndaris_guest_register.report_guest_book', book.ids)
        for text in ("Olive Tree House", *texts):
            self.assertIn(text, html.decode())

    def test_overview(self):
        self.assertEqual(self.guest_property.waiting_count, 1)
        self.assertEqual((self.guest_property.todo_count, self.guest_property.late_count), (1, 0))
        self.stay.booked_at = self.now - timedelta(days=2)
        self.guest_property.invalidate_recordset()
        self.assertEqual((self.guest_property.todo_count, self.guest_property.late_count), (1, 1))
        action = self.guest_property.with_context(guest_stay_filter='waiting').action_open_stays()
        self.assertEqual(action['context']['search_default_waiting'], 1)
