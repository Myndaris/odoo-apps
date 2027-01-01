from datetime import date, datetime, timedelta

from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests import tagged
from odoo.tools import SQL, email_normalize, mute_logger

from .common import MailingRestCommon


@tagged('post_install', '-at_install')
class TestMailingRest(MailingRestCommon):

    def test_limit_leaves_people_out(self):
        first = self._send(self._create_mailing(contact_list_ids=[(6, 0, self.newsletter.ids)]))
        self.assertEqual(len(self._sent_to(first)), 4)
        self.assertFalse(first.myndaris_rest_count)

        eva = self.env['mailing.contact'].create({
            'name': "Eva", 'email': "eva@example.com", 'list_ids': [(4, self.newsletter.id)]})
        second = self._send(self._create_mailing(subject="More news"))
        self.assertEqual(self._sent_to(second), {eva.email})
        self.assertEqual(len(self._left_out(second)), 4)
        self.assertEqual((second.state, second.sent, second.canceled, second.expected), ('done', 1, 4, 5))
        self.assertEqual(second.received_ratio, 100, "People who rest must not spoil the statistics")
        self.assertEqual(second.myndaris_rest_count, 4)
        self.assertIn("4 people were left out", second.myndaris_rest_message)
        trace = second.mailing_trace_ids.filtered(lambda trace: trace.res_id == self.anna.id)
        self.assertIn("Already received 1 email in the last 7 days", trace.failure_reason)
        self.assertFalse(trace.sent_datetime)

    def test_everyone_resting(self):
        self._create_past(self.contacts, 1)
        mailing = self._send(self._create_mailing())
        self.assertEqual((mailing.state, mailing.sent, mailing.canceled), ('done', 0, 4))

    def test_days_and_maximum(self):
        self._create_past(self.anna, 8)
        self._create_past(self.ben, 6)
        self._create_past(self.carla, 6)
        self._create_past(self.carla, 2)
        self.assertEqual(self._create_mailing()._myndaris_rest_people_ids(), set((self.ben + self.carla).ids))
        self.env.company.myndaris_rest_max = 2
        mailing = self._send(self._create_mailing())
        self.assertEqual(self._left_out(mailing), {self.carla.email})
        trace = mailing.mailing_trace_ids.filtered(lambda trace: trace.res_id == self.carla.id)
        self.assertIn("Already received 2 emails", trace.failure_reason)

    def _free_dates(self, mailing):
        return dict(self.env.execute_query(
            SQL("SELECT people.email, people.free_date FROM (%s) AS people", mailing._myndaris_rest_people_sql())))

    @freeze_time('2027-03-15 08:00:00')  # a Monday, 9:00 in Madrid
    def test_calendar_days(self):
        """A weekly mailing at the same hour reaches everyone, although the last emails left some minutes later."""
        self.env.user.tz = 'Europe/Madrid'
        self._create_past(self.anna, 0, sent_datetime=datetime(2027, 3, 8, 8, 5))
        self._create_past(self.ben, 0, sent_datetime=datetime(2027, 3, 8, 22, 59))  # 23:59 on Monday
        self._create_past(self.carla, 0, sent_datetime=datetime(2027, 3, 8, 23, 0))  # 0:00 on Tuesday
        mailing = self._create_mailing()
        self.assertEqual(self._free_dates(mailing), {self.carla.email: date(2027, 3, 16)})
        scheduled = self._create_mailing(schedule_type='scheduled', schedule_date=datetime(2027, 3, 15, 23, 0))
        self.assertFalse(scheduled.myndaris_rest_count, "It is Tuesday in Madrid")
        self._send(mailing)
        self.assertEqual(self._left_out(mailing), {self.carla.email})

    @freeze_time('2027-03-15 08:00:00')
    def test_limit_of_one_day(self):
        self.env.user.tz = 'Europe/Madrid'
        self.env.company.myndaris_rest_days = 1
        self._create_past(self.anna, 0, sent_datetime=datetime(2027, 3, 14, 22, 59))
        self._create_past(self.ben, 0, sent_datetime=datetime(2027, 3, 14, 23, 1))
        mailing = self._create_mailing()
        self.assertEqual(self._free_dates(mailing), {self.ben.email: date(2027, 3, 16)})
        self._send(mailing)
        left_out = mailing.mailing_trace_ids.filtered(lambda trace: trace.failure_type == 'myndaris_rest')
        self.assertEqual((left_out.email, left_out.failure_reason), (self.ben.email, "Already received 1 email today."))

    @freeze_time('2027-04-02 08:00:00')
    def test_calendar_days_when_the_clocks_change(self):
        """Madrid went from UTC+1 to UTC+2 on 28 March."""
        self.env.user.tz = 'Europe/Madrid'
        self._create_past(self.anna, 0, sent_datetime=datetime(2027, 3, 26, 22, 59))
        self._create_past(self.ben, 0, sent_datetime=datetime(2027, 3, 26, 23, 0))
        self._create_past(self.carla, 0, sent_datetime=datetime(2027, 4, 1, 22, 0))
        self.assertEqual(self._free_dates(self._create_mailing()), {
            self.ben.email: date(2027, 4, 3), self.carla.email: date(2027, 4, 9)})

    def test_emails_in_the_queue_rest_until_their_day(self):
        other = self._create_mailing(state='done')
        self.env['mail.mail'].create({
            'email_to': self.anna.email, 'mailing_id': other.id, 'state': 'outgoing',
            'mailing_trace_ids': [(0, 0, {
                'mass_mailing_id': other.id, 'model': 'mailing.contact', 'res_id': self.anna.id,
                'email': self.anna.email})],
        })
        now = fields.Datetime.now()
        mailing = self._create_mailing(schedule_type='scheduled', schedule_date=now + timedelta(days=6))
        self.assertEqual(mailing.myndaris_rest_count, 1)
        mailing.schedule_date = now + timedelta(days=7)
        self.assertFalse(mailing.myndaris_rest_count)

    def test_address_in_sql(self):
        address_sql = self.env['mailing.trace']._myndaris_rest_address_sql
        for email in (
            'anna@example.com', 'Anna@Example.COM', ' anna@example.com ', '<anna@example.com>',
            '"Gray, Anna" <Anna@example.com>', 'Anna Gray <anna@example.com>', '"info@example.com" <anna@example.com>',
            'anna@example.com, ben@example.com', 'anna@example.com,"Ben" <ben@example.com>',
            '"Anna" <anna@example.com>, "Ben" <ben@example.com>',
        ):
            with self.subTest(email=email):
                [[address]] = self.env.execute_query(SQL("SELECT %s", address_sql(SQL("%s::varchar", email))))
                self.assertEqual(address, 'anna@example.com')
                self.assertEqual(address, email_normalize(email, strict=False))

    def test_recipient_with_several_addresses(self):
        self.anna.email = "anna@example.com, gray@example.com"
        partner = self.env['res.partner'].create({'name': "Felix", 'email': "felix@example.com, braun@example.com"})
        for first, second, email in (
            (self._create_mailing(), self._create_mailing(), self.anna.email_normalized),
            (self._create_partner_mailing(partner), self._create_partner_mailing(partner), partner.email_normalized),
        ):
            with self.subTest(email=email):
                self._send(first)
                self.assertFalse(self._left_out(first))
                second.invalidate_recordset()
                self.assertEqual(second.myndaris_rest_count, len(first.mailing_trace_ids))
                self._send(second)
                self.assertEqual((second.sent, second.canceled), (0, len(first.mailing_trace_ids)))
                self.assertEqual(
                    set(second.mailing_trace_ids.mapped('failure_type')), {'myndaris_rest'}, "As the notice said")

    def test_no_message_for_the_people_left_out(self):
        """The chatter of a customer must not show an email that was never sent."""
        partners = self.env['res.partner'].create([
            {'name': name, 'email': f"{name.lower()}@example.com"} for name in ("Anna", "Felix")])
        self._create_past(self.anna, 1)
        mailing = self._create_partner_mailing(partners, reply_to_mode='new', reply_to="hello@example.com")
        with self.mock_mail_gateway(mail_unlink_sent=True):  # by default the emails are not really deleted in the tests
            mailing.action_send_mail()
        mailing.invalidate_recordset()
        self.assertEqual((mailing.sent, mailing.canceled, mailing.expected), (1, 1, 2))
        self.assertEqual(self._left_out(mailing), {self.anna.email})
        self.assertFalse(self.env['mail.message'].search([
            ('model', '=', 'res.partner'), ('res_id', '=', partners[0].id), ('message_type', '=', 'email_outgoing')]))
        self.assertFalse(self.env['mail.mail'].search([
            ('mailing_id', '=', mailing.id), ('failure_type', '!=', False)]))

    def test_mailing_options(self):
        self._create_past(self.contacts, 3)
        self.assertEqual(self._create_mailing().myndaris_rest_count, 4)
        self.assertFalse(self._create_mailing(myndaris_rest_mode='off').myndaris_rest_count)
        custom = self._create_mailing(myndaris_rest_mode='custom', myndaris_rest_max=1, myndaris_rest_days=2)
        self.assertEqual((custom.myndaris_rest_count, custom.myndaris_rest_rule), (0, "1 email every 2 days"))
        custom.myndaris_rest_days = 30
        self.assertEqual(custom.myndaris_rest_count, 4)

        self.assertEqual(len(self._sent_to(self._send(self._create_mailing(myndaris_rest_mode='off')))), 4)
        self.env.company.myndaris_rest_active = False
        mailing = self._create_mailing()
        self.assertEqual((mailing.myndaris_rest_count, mailing.myndaris_rest_rule), (0, "No limit"))
        self.assertEqual(len(self._sent_to(self._send(mailing))), 4)

    def test_only_received_mailings_count(self):
        self._create_past(self.anna, 1, trace_status='bounce')
        self._create_past(self.ben, 1, trace_status='error')
        self._create_past(self.carla, 1, trace_status='cancel', sent_datetime=False)
        self._create_past(self.dario, 1, trace_status='open', mailing=self._create_mailing(
            state='done', myndaris_rest_counts=False))
        self.assertFalse(self._create_mailing().myndaris_rest_count)

    @mute_logger('odoo.addons.mail.models.mail_mail')
    def test_test_emails_do_not_count(self):
        mailing = self._create_mailing()
        with self.mock_mail_gateway():
            self.env['mailing.mailing.test'].create({
                'email_to': self.anna.email, 'mass_mailing_id': mailing.id}).send_mail_test()
            self.env['mail.mail'].create({
                'email_to': self.ben.email, 'subject': "Your order", 'body_html': "<p>Thanks</p>"}).send()
        self.assertFalse(self._create_mailing().myndaris_rest_count)

    def test_emails_waiting_in_the_queue_count(self):
        other = self._create_mailing(state='done')
        mails = self.env['mail.mail'].create([{
            'email_to': contact.email, 'mailing_id': other.id, 'state': state,
            'mailing_trace_ids': [(0, 0, {
                'mass_mailing_id': other.id, 'model': 'mailing.contact', 'res_id': contact.id, 'email': contact.email})],
        } for contact, state in ((self.anna, 'outgoing'), (self.ben, 'cancel'))])
        self.assertEqual(mails.mailing_trace_ids.mapped('trace_status'), ['outgoing', 'outgoing'])
        self.assertEqual(self._create_mailing()._myndaris_rest_people_ids(), set(self.anna.ids))

    def test_same_person_in_other_models(self):
        """The address is what counts, in any model and however it is written."""
        self._create_past(self.anna, 2, email='"Anna Gray" <ANNA@Example.com>')
        partners = self.env['res.partner'].create([
            {'name': "Anna Gray", 'email': '"Anna" <Anna@example.com>'},
            {'name': "Felix", 'email': "felix@example.com"},
        ])
        mailing = self._create_partner_mailing(partners)
        self.assertEqual(mailing._myndaris_rest_people_ids(), {partners[0].id})
        self._send(mailing)
        left_out = mailing.mailing_trace_ids.filtered(lambda trace: trace.failure_type == 'myndaris_rest')
        self.assertEqual(left_out.res_id, partners[0].id)
        self.assertEqual(mailing.sent, 1)

    def test_list_that_ignores_the_limit(self):
        self._create_past(self.contacts, 1)
        alerts = self.env['mailing.list'].create({'name': "Price alerts", 'myndaris_rest_exempt': True})
        self.env['mailing.subscription'].create([
            {'list_id': alerts.id, 'contact_id': self.anna.id},
            {'list_id': alerts.id, 'contact_id': self.ben.id, 'opt_out': True},
        ])
        mailing = self._create_mailing(contact_list_ids=[(6, 0, (self.newsletter + alerts).ids)])
        self.assertEqual(mailing._myndaris_rest_people_ids(), set((self.ben + self.carla + self.dario).ids))
        self._send(mailing)
        self.assertEqual(self._sent_to(mailing), {self.anna.email})

    def test_same_person_in_a_list_that_ignores_the_limit(self):
        """Whoever is also in that list with another contact receives the mailing, once."""
        self._create_past(self.anna, 1)
        alerts = self.env['mailing.list'].create({'name': "Price alerts", 'myndaris_rest_exempt': True})
        for name in ("Aaron", "Zoe"):  # before and after Anna in the order of sending
            with self.subTest(name=name):
                other = self.env['mailing.contact'].create({
                    'name': name, 'email': self.anna.email, 'list_ids': [(4, alerts.id)]})
                mailing = self._create_mailing(
                    contact_list_ids=[(6, 0, (self.newsletter + alerts).ids)], myndaris_rest_later=True,
                    myndaris_rest_counts=False)
                self.assertFalse(mailing.myndaris_rest_count)
                self._send(mailing)
                traces = mailing.mailing_trace_ids.filtered(lambda trace: trace.email == self.anna.email)
                self.assertEqual(sorted(traces.mapped('trace_status')), ['cancel', 'sent'])
                self.assertEqual(set(traces.mapped('failure_type')), {False, 'mail_dup'})
                self.assertFalse(mailing.myndaris_rest_followup_ids)
                other.unlink()

    def test_duplicated_people_who_rest(self):
        self._create_past(self.anna, 1)
        self.env['mailing.contact'].create({
            'name': "Anna again", 'email': self.anna.email, 'list_ids': [(4, self.newsletter.id)]})
        mailing = self._create_mailing()
        self.assertEqual(mailing.myndaris_rest_count, 2)
        self._send(mailing)
        self.assertEqual((mailing.myndaris_rest_count, mailing.sent, mailing.canceled), (2, 3, 2))

    def test_notice_matches_the_result(self):
        self._create_past(self.anna + self.ben + self.carla, 2)
        self.env['mail.blacklist']._add(self.ben.email)
        self.newsletter.subscription_ids.filtered(lambda sub: sub.contact_id == self.carla).opt_out = True
        mailing = self._create_mailing().with_user(self.user_marketing)
        self.assertEqual(mailing.myndaris_rest_count, 1)
        self.assertIn("1 of the", mailing.myndaris_rest_message)
        self.assertIn("will be left out", mailing.myndaris_rest_message)
        self._send(mailing)
        self.assertEqual(self._left_out(mailing), {self.anna.email})
        self.assertEqual(self._sent_to(mailing), {self.dario.email})
        self.assertEqual(
            set(mailing.mailing_trace_ids.mapped('failure_type')), {'myndaris_rest', 'mail_bl', 'mail_optout', False})

    def test_notice_on_the_scheduled_date(self):
        self._create_past(self.contacts, 2)
        mailing = self._create_mailing(
            schedule_type='scheduled', schedule_date=fields.Datetime.now() + timedelta(days=3))
        self.assertEqual(mailing.myndaris_rest_count, 4)
        mailing.schedule_date = fields.Datetime.now() + timedelta(days=6)
        self.assertFalse(mailing.myndaris_rest_count)
        self.assertEqual(mailing.myndaris_rest_message, "None of the recipients is resting.")

    def test_companies(self):
        other = self.env['res.company'].create({'name': "Other company"})
        past = self._create_past(self.contacts, 1)
        self.assertEqual(past.myndaris_rest_company_id, self.env.company)
        mailing = self._create_mailing(myndaris_rest_company_id=other.id)
        self.assertEqual(mailing.myndaris_rest_count, 4)
        other.myndaris_rest_all_companies = False
        mailing = self._create_mailing(myndaris_rest_company_id=other.id)
        self.assertFalse(mailing.myndaris_rest_count)
        self.assertEqual(len(self._sent_to(self._send(mailing))), 4)
        self.assertEqual(self._create_mailing().myndaris_rest_count, 4)

    def test_ab_test(self):
        """Test versions are drawn among people who can receive them. The final version decides about the others."""
        self._create_past(self.anna + self.ben, 1)
        campaign = self.env['utm.campaign'].create({'name': "Summer", 'ab_testing_winner_selection': 'manual'})
        version = self._create_mailing(ab_testing_enabled=True, ab_testing_pc=50, campaign_id=campaign.id)
        for _attempt in range(5):
            self.assertEqual(set(version._get_remaining_recipients()), set((self.carla + self.dario).ids))
        version.ab_testing_pc = 25
        version.myndaris_rest_later = True
        self.assertIn("2 of the 4 recipients are resting", version.myndaris_rest_message)
        self.assertIn("This test version", version.myndaris_rest_message)
        version.myndaris_rest_later = False
        self._send(version)
        self.assertEqual((version.sent, version.canceled), (1, 0))

        version.action_select_as_winner()
        winner = campaign.ab_testing_winner_mailing_id
        self.assertEqual(winner.myndaris_rest_mode, 'general')
        self.assertEqual(winner.myndaris_rest_count, 2)
        self.assertIn(
            "2 of the 3 recipients are resting", winner.myndaris_rest_message, "Without the one of the test version")
        self._send(winner)
        self.assertEqual(self._left_out(winner), {self.anna.email, self.ben.email})
        self.assertEqual(self._sent_to(version) | self._sent_to(winner), {self.carla.email, self.dario.email})
        self.assertEqual(winner.sent, 1)

    def test_duplicates_in_an_ab_test(self):
        """Whoever received the test version is a duplicate in the final one, and not someone who was left out."""
        twins = self.env['mailing.list'].create({'name': "Twins"})
        self.env['mailing.contact'].create([
            {'name': name, 'email': "twin@example.com", 'list_ids': [(4, twins.id)]} for name in ("One", "Two")])
        campaign = self.env['utm.campaign'].create({'name': "Summer", 'ab_testing_winner_selection': 'manual'})
        version = self._send(self._create_mailing(
            contact_list_ids=[(6, 0, twins.ids)], ab_testing_enabled=True, ab_testing_pc=50, campaign_id=campaign.id,
            myndaris_rest_later=True))
        self.assertEqual(version.sent, 1)
        version.action_select_as_winner()
        winner = campaign.ab_testing_winner_mailing_id
        self.assertFalse(winner.myndaris_rest_count)
        self._send(winner)
        self.assertEqual(winner.mailing_trace_ids.mapped('failure_type'), ['mail_dup'])
        self.assertFalse(winner.myndaris_rest_followup_ids)

    def test_mailing_from_a_list_of_records(self):
        """Mailings that start in a list of customers follow the general limit too."""
        partners = self.env['res.partner'].create([
            {'name': "Anna", 'email': self.anna.email}, {'name': "Felix", 'email': "felix@example.com"}])
        self._create_past(self.anna, 1)
        mailing = self._create_partner_mailing(partners, state='done')
        composer = self.env['mail.compose.message'].with_context(active_ids=partners.ids).create({
            'composition_mode': 'mass_mail', 'model': 'res.partner', 'subject': "Offer", 'body': "<p>Offer</p>",
            'mass_mailing_id': mailing.id,
        })
        with self.mock_mail_gateway():
            composer._action_send_mail()
        self.assertEqual(self._left_out(mailing), {self.anna.email})
        self.assertEqual(self._sent_to(mailing), {"felix@example.com"})

    def test_resend_of_the_same_mailing(self):
        """With the module Resend to Non-Openers, the first mailing does not count for its own resend."""
        if 'myndaris_resend_source_id' not in self.env['mailing.mailing']._fields:
            self.skipTest("Resend to Non-Openers is not installed")
        first = self._create_past(self.contacts, 3)
        self._create_past(self.ben, 1)
        resend = self._create_mailing(
            subject="Second chance", myndaris_resend_source_id=first.id, myndaris_resend_mode='not_opened')
        self.assertEqual(resend.myndaris_rest_count, 1)
        self._send(resend)
        self.assertEqual(self._sent_to(resend), {'anna@example.com', 'carla@example.com', 'dario@example.com'})
        self.assertEqual(self._left_out(resend), {'ben@example.com'})

    def test_wrong_numbers(self):
        for values in ({'myndaris_rest_max': 0}, {'myndaris_rest_days': 0}, {'myndaris_rest_days': 400}):
            with self.subTest(values=values):
                with self.assertRaises(ValidationError), self.cr.savepoint():
                    self.env.company.write(values)
                with self.assertRaises(ValidationError), self.cr.savepoint():
                    self._create_mailing(myndaris_rest_mode='custom', **values)
