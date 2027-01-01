from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, new_test_user, tagged

from .common import ResendCommon


@tagged('post_install', '-at_install')
class TestResendWizard(ResendCommon):

    def test_content_of_the_resend(self):
        self.mailing.attachment_ids = self.env['ir.attachment'].create({'name': "menu.txt", 'raw': b"Soup"})
        form = Form(self.env['myndaris.mailing.resend'].with_context(default_mailing_id=self.mailing.id))
        self.assertEqual(form.subject, "News")
        self.assertEqual(form.preview, "What is new this month")
        self.assertEqual(form.recipients, 5)
        form.subject = "Did you see it?"
        form.preview = "Just in case"
        form.email_from = "hello@example.com"
        action = form.save().action_send()
        resend = self.env['mailing.mailing'].browse(action['res_id'])
        self.assertEqual(resend.subject, "Did you see it?")
        self.assertEqual(resend.preview, "Just in case")
        self.assertEqual(resend.email_from, "hello@example.com")
        self.assertEqual(resend.body_html, self.mailing.body_html)
        self.assertEqual(resend.contact_list_ids, self.newsletter)
        self.assertEqual((resend.state, resend.schedule_type), ('in_queue', 'now'))
        self.assertEqual(resend.attachment_ids.name, "menu.txt")
        # the files of the first mailing survive the deletion of its resend
        resend.action_cancel()
        resend.unlink()
        self.assertTrue(self.mailing.attachment_ids.exists())

    def test_minimum_wait(self):
        mailing = self._create_sent(self.contacts, days=1)
        wizard = self._create_wizard(mailing)
        self.assertEqual(wizard.wait_days, 3)
        self.assertEqual(wizard.departure, mailing.sent_date + timedelta(days=3))
        resend = self.env['mailing.mailing'].browse(wizard.action_send()['res_id'])
        self.assertEqual(resend.schedule_type, 'scheduled')
        self.assertEqual(resend.schedule_date, mailing.sent_date + timedelta(days=3))
        self._run_queue()
        self.assertEqual(resend.state, 'in_queue')
        wizard.wait_days = 0
        self.assertFalse(wizard.departure)
        with self.assertRaises(ValidationError):
            wizard.wait_days = -1

    def test_date_before_the_end_of_the_wait(self):
        mailing = self._create_sent(self.contacts, days=1)
        now = fields.Datetime.now()
        wizard = self._create_wizard(mailing, schedule_type='scheduled', schedule_date=now + timedelta(days=1))
        with self.assertRaises(UserError):
            wizard.action_send()
        wizard.schedule_date = now + timedelta(days=4)
        resend = self.env['mailing.mailing'].browse(wizard.action_send()['res_id'])
        self.assertEqual(resend.schedule_date, wizard.schedule_date)
        # a date in the past
        wizard = self._create_wizard(schedule_type='scheduled', schedule_date=now - timedelta(hours=2))
        with self.assertRaises(UserError):
            wizard.action_send()

    def test_wait_since_the_last_resend(self):
        resend = self._resend()
        wizard = self._create_wizard()
        self.assertEqual(wizard.sent_date, resend.sent_date)
        self.assertTrue(wizard.departure)

    def test_a_resend_that_reached_nobody_does_not_count(self):
        resend = self._create_wizard()._create_resend()
        resend.write({'state': 'done', 'sent_date': fields.Datetime.now()})
        wizard = self._create_wizard()
        self.assertEqual(wizard.sent_date, self.mailing.sent_date)
        self.assertFalse(wizard.departure)

    def test_one_resend_at_a_time(self):
        """Otherwise the same people would receive two together, or the second one would be for nobody."""
        self.env['res.config.settings'].create({'myndaris_resend_max': 2}).execute()
        Mailing = self.env['mailing.mailing']
        first = Mailing.browse(self._create_wizard().action_send()['res_id'])
        wizard = self._create_wizard()
        self.assertEqual(wizard.waiting_id, first)
        with self.assertRaises(UserError):
            wizard.action_send()
        self.assertEqual(self.mailing.myndaris_resend_ids, first)
        draft = Mailing.browse(wizard.action_prepare()['res_id'])
        with self.assertRaises(UserError):
            draft.action_put_in_queue()
        self._run_queue()
        self.assertEqual(len(first.mailing_trace_ids), 5)
        self.assertEqual(draft.state, 'draft')
        self.assertFalse(self._create_wizard().waiting_id)
        draft.action_put_in_queue()
        self._run_queue()
        self.assertEqual((draft.state, len(draft.mailing_trace_ids)), ('done', 5))

    def test_nobody_left(self):
        self.mailing.mailing_trace_ids.set_opened()
        with self.assertRaises(UserError):
            self._create_wizard().action_send()
        # those who open it from now on may not click
        mailing = self._create_sent(self.contacts, days=1)
        with self.assertRaises(UserError):
            self._create_wizard(mailing, mode='opened_not_clicked', wait_days=0).action_send()
        self.assertTrue(self._create_wizard(mailing, mode='opened_not_clicked').action_send())

    def test_draft(self):
        wizard = self._create_wizard(self._create_sent(self.contacts, days=1))
        resend = self.env['mailing.mailing'].browse(wizard.action_prepare()['res_id'])
        self.assertEqual(resend.state, 'draft')
        self.assertEqual(resend.schedule_date, wizard.departure)
        self.assertEqual(resend.myndaris_resend_recipients, 5)
        people = resend.action_myndaris_resend_people()
        self.assertEqual(self.env[people['res_model']].search(people['domain']), self.contacts)

    def test_only_sent_mailings(self):
        draft = self._create_mailing()
        with self.assertRaises(UserError):
            draft.action_myndaris_resend()
        with self.assertRaises(UserError):
            self._create_wizard(draft)._create_resend()

    def test_access(self):
        marketer = new_test_user(
            self.env, login='resend_marketer', groups='base.group_user,mass_mailing.group_mass_mailing_user')
        employee = new_test_user(self.env, login='resend_employee', groups='base.group_user')
        with self.assertRaises(AccessError):
            self.env['myndaris.mailing.resend'].with_user(employee).create({'mailing_id': self.mailing.id})
        wizard = self.env['myndaris.mailing.resend'].with_user(marketer).create({
            'mailing_id': self.mailing.id, 'subject': "Did you see it?"})
        resend = self.env['mailing.mailing'].with_user(marketer).browse(wizard.action_send()['res_id'])
        self.assertEqual(resend.state, 'in_queue')
        self.assertEqual(Form(resend).myndaris_resend_recipients, 5)
        people = resend.action_myndaris_resend_people()
        self.assertEqual(self.env[people['res_model']].search(people['domain']), self.contacts)

    def test_the_numbers_do_not_reveal_other_data(self):
        """The user writes the filter: it cannot ask about what that user is not allowed to read."""
        marketer = new_test_user(
            self.env, login='resend_marketer', groups='base.group_user,mass_mailing.group_mass_mailing_user')
        self.mailing.mail_server_id = self.env['ir.mail_server'].create({
            'name': "Shop", 'smtp_host': "smtp.example.com", 'smtp_pass': "secret"})
        resend = self._create_wizard()._create_resend()
        secret = "[('list_ids.mailing_ids.mail_server_id.smtp_pass', '=like', 's%')]"
        (self.mailing + resend).write({'mailing_domain': secret})
        self.assertEqual(len(resend._get_recipients()), 5)
        self.env.invalidate_all()
        with self.assertRaises(AccessError):
            resend.with_user(marketer).myndaris_resend_recipients
        with self.assertRaises(AccessError):
            resend.with_user(marketer).action_myndaris_resend_people()
        with self.assertRaises(AccessError):
            self._create_wizard().with_user(marketer).recipients

    def test_settings(self):
        settings = self.env['res.config.settings'].create({'myndaris_resend_wait_days': 5, 'myndaris_resend_max': 2})
        settings.execute()
        self.assertEqual(self._create_wizard().wait_days, 5)
        self.assertEqual(self._create_mailing().myndaris_resend_auto_days, 5)
        self.assertEqual(self.env['mailing.mailing']._myndaris_resend_setting('max_resends'), 2)
        with self.assertRaises(ValidationError):
            self.env['res.config.settings'].create({'myndaris_resend_max': 0})
