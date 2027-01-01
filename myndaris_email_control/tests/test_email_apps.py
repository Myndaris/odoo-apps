from datetime import timedelta

from odoo import fields
from odoo.tests import tagged

from .common import EmailControlCommon


@tagged('post_install', '-at_install')
class TestEmailApps(EmailControlCommon):
    """Emails of other apps. Each test is skipped if its app is not installed."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.other = cls.env['res.company'].create({'name': "Second shop"})
        cls.luis.write({'company_id': cls.other.id, 'company_ids': [(6, 0, cls.other.ids)]})

    def _needs(self, model):
        if model not in self.env:
            self.skipTest(f"The app of {model} is not installed")

    def _assert_follows_second_company(self, code, function, address):
        """The scheduled job runs in the main company, but only the switch of the second one counts."""
        rule = self._switch_off(code)
        self.assertEqual(self._sent_to(function), [address])
        rule.with_company(self.other).enabled = False
        self.assertEqual(self._sent_to(function), [])
        self.assertEqual((self.Stopped.search([]).rule_id, self.Stopped.search([]).company_id), (rule, self.other))

    def test_meeting_reminder_with_its_own_template(self):
        self._needs('calendar.event')
        alarm = self.env['calendar.alarm'].create({'name': "1 hour", 'alarm_type': 'email', 'duration': 1, 'interval': 'hours'})
        alarm.mail_template_id = self.env.ref('calendar.calendar_template_meeting_reminder').copy()
        start = fields.Datetime.now() + timedelta(minutes=30)
        self.env['calendar.event'].with_context(no_mail_to_attendees=True).create({
            'name': "Visit", 'start': start, 'stop': start + timedelta(hours=1), 'user_id': self.luis.id,
            'partner_ids': [(6, 0, self.customer.ids)], 'alarm_ids': [(6, 0, alarm.ids)],
        })
        self.env.flush_all()
        self._assert_follows_second_company(
            'calendar_reminder', self.env['calendar.alarm_manager']._send_reminder, 'clara@example.net')

    def test_digest_of_another_company(self):
        self._needs('digest.digest')
        digest = self.env['digest.digest'].create({'name': "Figures", 'user_ids': [(6, 0, self.luis.ids)]})
        self._assert_follows_second_company('digest', digest.action_send_manual, 'luis@example.com')

    def test_answer_of_a_moderator(self):
        self._needs('mail.group')
        group = self.env['mail.group'].create({
            'name': "Neighbours", 'moderation': True, 'moderator_ids': [(6, 0, self.ana.ids)]})
        group.message_post(body="Buy my car", subject="Offer", email_from='clara@example.net')
        message = self.env['mail.group.message'].search([('mail_group_id', '=', group.id)])
        self._pause()
        self.assertEqual(self._sent_to(
            lambda: message.action_moderate_reject_with_comment("Not accepted", "We only speak about the street")),
            ['clara@example.net'])

    def test_invoice_sent_by_a_program(self):
        self._needs('sale.order')
        if not self.env['account.journal'].search([('type', '=', 'sale'), ('company_id', '=', self.company.id)]):
            self.skipTest("The company has no sales journal")
        invoice = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': self.customer.id,
            'invoice_line_ids': [(0, 0, {'name': "Gift", 'quantity': 1, 'price_unit': 0, 'tax_ids': False})],
        })
        invoice.action_post()
        rule = self._switch_off('sale_invoice')
        self.assertEqual(self._sent_to(lambda: self.env['account.move.send']._generate_and_send_invoices_post_commit(
            invoice, allow_raising=False, allow_fallback_pdf=True)), [])
        self.assertEqual(self.Stopped.search([]).rule_id, rule)
