import base64
import json
from datetime import timedelta
from email.message import EmailMessage
from unittest.mock import patch

from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from ..models.origin import KEY, get_origin, mark, replace
from .common import EmailControlCommon


@tagged('post_install', '-at_install')
class TestEmailControl(EmailControlCommon):
    """What is stopped and what is always sent."""

    def _assign(self):
        self.document.user_id = False
        self.flush_tracking()
        return self._sent_to(lambda: self.document.write({'user_id': self.luis.id}))

    def test_nothing_is_stopped_after_installing(self):
        self.assertFalse(self.Rule.search([]).stopped_company_ids)
        self.assertTrue(self.Rule._is_idle())
        self.assertEqual(self._assign(), ['luis@example.com'])
        self.assertFalse(self.Stopped.search([]))

    def test_assignment_switched_off(self):
        rule = self._switch_off('assigned_other')
        self.assertEqual(self._assign(), [])
        notification = self.env['mail.notification'].search([
            ('res_partner_id', '=', self.luis.partner_id.id), ('mail_message_id.res_id', '=', self.document.id)])
        self.assertEqual(notification.notification_status, 'canceled')
        log = self.Stopped.search([('rule_id', '=', rule.id)])
        self.assertEqual(log.reason, 'switch')
        self.assertEqual(log.audience, 'internal')
        self.assertEqual(log.recipient_count, 1)
        self.assertEqual((log.res_model, log.res_id), ('res.partner', self.document.id))
        self.assertEqual(log.document_name, "Contact: Garden project")
        rule.enabled = True
        self.assertEqual(self._assign(), ['luis@example.com'])

    def test_each_company_has_its_own_switches(self):
        self._switch_off('assigned_other')
        other = self.env['res.company'].create({'name': "Second shop"})
        self.document.company_id = other
        self.assertEqual(self._assign(), ['luis@example.com'], "The document belongs to a company that sends it")
        rule = self._rule('assigned_other')
        self.assertFalse(rule.enabled)
        self.assertTrue(rule.with_company(other).enabled)
        rule.with_company(other).enabled = False
        rule.enabled = True
        self.assertEqual(rule.stopped_company_ids, other)
        self.assertEqual(self._assign(), [])
        self.assertEqual(self.Stopped.search([], limit=1).company_id, other)

    def test_email_without_the_company_in_its_document(self):
        """Scheduled jobs always run in the main company, whoever the email is about."""
        other = self.env['res.company'].create({'name': "Second shop"})
        self.luis.write({'company_id': other.id, 'company_ids': [(6, 0, other.ids)]})
        self.document.write({'company_id': False, 'user_id': self.luis.id})
        self.document.message_subscribe(partner_ids=self.customer.ids)
        self.flush_tracking()

        def post():
            self.document.message_post(body="News", message_type='notification', subtype_xmlid='mail.mt_comment')

        def summary():
            replace(self.env['mail.mail'], 'notices_other').create({
                'subject': "Summary", 'body_html': "Text", 'email_to': self.luis.email_formatted})

        rule = self._switch_off('notices_other')
        self._pause()
        self.assertEqual(self._sent_to(post), ['clara@example.net', 'luis@example.com'])
        self.assertEqual(self._sent_to(summary), ['luis@example.com'])
        rule.with_company(other).enabled = False
        other.myndaris_email_pause_until = fields.Datetime.now() + timedelta(days=1)
        self.assertEqual(self._sent_to(post), ['luis@example.com'])
        self.assertEqual(self._sent_to(summary), [])
        self.assertEqual(self.Stopped.search([]).company_id, other)

    def test_messages_of_people_are_never_stopped(self):
        self.Rule.search([('locked', '=', False)]).action_switch_off()
        self._pause()
        self.assertEqual(self._sent_to(lambda: self.document.with_user(self.ana).message_post(
            body="Hello", message_type='comment', subtype_xmlid='mail.mt_comment', partner_ids=self.customer.ids,
        )), ['clara@example.net'])
        for mode in ('comment', 'mass_mail'):
            composer = self.env['mail.compose.message'].with_user(self.ana).create({
                'composition_mode': mode,
                'model': 'res.partner',
                'res_ids': self.document.ids,
                'subject': "Offer",
                'body': '<p>Hello</p>',
                'partner_ids': self.customer.ids,
                'template_id': self.template.id if mode == 'mass_mail' else False,
            })
            self.assertEqual(self._sent_to(composer._action_send_mail), ['clara@example.net'], mode)
        self.assertFalse(self.Stopped.search([]))

    def test_automatic_message_for_customers_and_colleagues(self):
        self.document.message_subscribe(partner_ids=(self.customer + self.luis.partner_id).ids)

        def post():
            self.document.message_post(body="It is on its way", message_type='notification', subtype_xmlid='mail.mt_comment')

        self.assertEqual(self._sent_to(post), ['clara@example.net', 'luis@example.com'])
        self._switch_off('updates_customer')
        self.assertEqual(self._sent_to(post), ['luis@example.com'])
        self._rule('updates_customer').enabled = True
        self._switch_off('updates_internal')
        self.assertEqual(self._sent_to(post), ['clara@example.net'])

    def test_inbox_of_colleagues_is_not_touched(self):
        self._switch_off('assigned_other')
        self.luis.notification_type = 'inbox'
        self._assign()
        notification = self.env['mail.notification'].search([
            ('res_partner_id', '=', self.luis.partner_id.id), ('mail_message_id.res_id', '=', self.document.id)], limit=1)
        self.assertEqual((notification.notification_type, notification.is_read), ('inbox', False))
        self.assertFalse(self.Stopped.search([]))

    def test_template_of_a_stage(self):
        def templates(records, changes):
            return {'ref': (self.template, {'composition_mode': 'mass_mail'})} if 'user_id' in changes else {}

        with patch.object(self.registry['res.partner'], '_track_template', templates):
            self.assertIn('clara@example.net', self._assign())
            rule = self._switch_off('stage_other')
            self.assertEqual(self._assign(), ['luis@example.com'])
            self.assertEqual(set(self.Stopped.search([('rule_id', '=', rule.id)]).mapped('audience')), {'external'})
            rule.enabled = True
            listed = self.Rule.create({
                'name': "Ready", 'code': 'test.ready', 'app_id': rule.app_id.id, 'module': 'mail', 'template_id': self.template.id})
            listed.enabled = False
            self.assertEqual(self._assign(), ['luis@example.com'], "A template with its own line follows its own switch")
            self.assertTrue(self.Stopped.search([('rule_id', '=', listed.id)]))

    def test_activity(self):
        def plan():
            self.document.activity_schedule('mail.mail_activity_data_call', user_id=self.luis.id, summary="Call")

        self.assertEqual(self._sent_to(plan), ['luis@example.com'])
        self._switch_off('activity_assigned')
        self.assertEqual(self._sent_to(plan), [])
        self.assertEqual(len(self.document.activity_ids), 2)

    def test_template_sent_by_an_app_or_by_an_automation_rule(self):
        def send():
            self.template.send_mail(self.document.id)

        action = self.env['ir.actions.server'].create({
            'name': "Send",
            'model_id': self.env['ir.model']._get_id('res.partner'),
            'state': 'mail_post',
            'mail_post_method': 'email',
            'template_id': self.template.id,
        }).with_context(active_model='res.partner', active_id=self.document.id, active_ids=self.document.ids)
        rule = self._switch_off('automation')
        self.assertEqual(self._sent_to(action.run), [])
        self.assertEqual(self.Stopped.search([]).rule_id, rule)
        self.assertEqual(self._sent_to(send), ['clara@example.net'], "Only automation rules are switched off")
        rule.enabled = True
        self.assertEqual(self._sent_to(action.run), ['clara@example.net'])

    def test_stopped_email_keeps_no_content(self):
        self._pause()
        attachments = [("order.txt", base64.b64encode(b"Secret file"))]
        mail = self.env['mail.mail'].browse(self.template.send_mail(
            self.document.id, force_send=True, email_values={'attachments': attachments}))
        self.assertEqual(mail.state, 'cancel')
        self.assertFalse(mail.body_html)
        self.assertFalse(mail.subject)
        self.assertFalse(mail.attachment_ids)
        self.assertFalse(self.env['ir.attachment'].search([
            ('res_model', '=', 'mail.message'), ('res_id', '=', mail.mail_message_id.id)]))
        self.assertNotIn(mail.mail_message_id, self.document.message_ids)
        log = self.Stopped.search([])
        self.assertEqual((log.mail_id, log.reason, log.audience, log.title), (mail, 'pause', 'external', "Other email of an app"))
        with patch.object(self.registry['ir.mail_server'], '_connect__', side_effect=OSError("No mail server")):
            mail.send()
        self.assertEqual(mail.state, 'cancel')
        with self.assertRaises(UserError):
            mail.mark_outgoing()
        message = mail.mail_message_id
        self.Stopped._gc_stopped()
        self.assertFalse(mail.exists())
        self.assertFalse(message.exists())
        self.assertTrue(log.exists())

    def test_pause_only_stops_emails_to_customers(self):
        self.document.message_subscribe(partner_ids=(self.customer + self.luis.partner_id).ids)
        self._pause(days=2)

        def post():
            self.document.message_post(body="News", message_type='notification', subtype_xmlid='mail.mt_comment')

        self.assertEqual(self._sent_to(post), ['luis@example.com'])
        self.assertEqual(self.Stopped.search([]).reason, 'pause')
        with freeze_time(fields.Datetime.now() + timedelta(days=3)):
            self.assertTrue(self.Rule._is_idle(), "The pause ends by itself")
            self.assertEqual(self._sent_to(post), ['clara@example.net', 'luis@example.com'])

    def test_direct_email_of_an_app_during_a_pause(self):
        self._pause()

        def send(address):
            return lambda: self.env['mail.mail'].create({'subject': "Report", 'body_html': "Text", 'email_to': address})

        self.assertEqual(self._sent_to(send('clara@example.net')), [])
        self.assertEqual(self._sent_to(send('ana@example.com')), ['ana@example.com'])

    def test_security_messages_are_always_sent(self):
        self._pause()
        portal = self.env['res.users'].create({
            'name': "Clara", 'login': 'clara@example.net', 'partner_id': self.customer.id,
            'group_ids': [(6, 0, self.env.ref('base.group_portal').ids)],
        })
        self.assertEqual(self._sent_to(
            lambda: portal._notify_security_setting_update("Security", "Your password has changed")), ['clara@example.net'])
        self.assertEqual(self._sent_to(lambda: self.env['mail.mail'].create({
            'subject': "Invitation", 'body_html': "Text", 'email_to': 'clara@example.net',
            'model': 'res.users', 'res_id': portal.id,
        })), ['clara@example.net'])

    def test_reply_to_a_rejected_email(self):
        received = EmailMessage()
        received['Message-Id'] = '<1@example.net>'

        def bounce():
            self.env['mail.thread']._routing_create_bounce_email('Clara <clara@example.net>', '<p>Not accepted</p>', received)

        self.assertEqual(self._sent_to(bounce), ['clara@example.net'])
        self._switch_off('bounce')
        self.assertEqual(self._sent_to(bounce), [])

    def test_origin_sent_by_a_browser_is_ignored(self):
        self._switch_off('updates_customer')
        self.document.message_subscribe(partner_ids=self.customer.ids)
        for value in ('person', 'security_alert'):
            document = self.document.with_context(myndaris_email_origin=value)
            self.assertEqual(self._sent_to(lambda document=document: document.message_post(
                body="News", message_type='notification', subtype_xmlid='mail.mt_comment')), [])

    def test_origins_of_two_emails_are_not_mixed(self):
        first = replace(self.document, 'template', 1)
        second = replace(self.document, 'template', 2)
        self.assertEqual([get_origin(record.env).template_id for record in (first, second)], [1, 2])
        self.assertEqual(get_origin(mark(second, 'person').env).template_id, 2)
        self.assertIsNone(get_origin(self.document.with_context(**{KEY: 'template'}).env))
        self.assertEqual(json.dumps(get_origin(first.env)), '"template"')

    def test_buttons_that_send_an_email_are_not_automatic(self):
        self._pause()
        wizard = self.env['mail.followers.edit'].create({
            'res_model': 'res.partner', 'res_ids': str(self.document.ids), 'operation': 'add', 'notify': True,
            'message': "Follow this", 'partner_ids': [(6, 0, self.customer.ids)],
        })
        self.assertEqual(self._sent_to(wizard.edit_followers), ['clara@example.net'])

    def test_email_written_in_the_list_of_emails(self):
        self._pause()
        saved = []

        def write():
            saved.extend(self.env['mail.mail'].web_save(
                {'subject': "Offer", 'body_html': "Text", 'email_to': 'clara@example.net'}, {'subject': {}}))

        self.assertEqual(self._sent_to(write), ['clara@example.net'])
        self.assertEqual(saved[0]['subject'], "Offer")

    def test_invitation_to_a_channel(self):
        self._pause()
        channel = self.env['discuss.channel'].create({'name': "Garden", 'channel_type': 'group'})
        self.assertEqual(self._sent_to(lambda: channel.invite_by_email(['clara@example.net'])), ['clara@example.net'])

    def test_methods_are_marked_once_and_can_be_released(self):
        model = self.registry['mail.followers.edit']
        hooked = model.edit_followers
        self.assertTrue(hasattr(hooked, 'myndaris_email_original'))
        self.Rule._register_hook()
        self.assertIs(model.edit_followers, hooked)
        self.Rule._unregister_hook()
        self.addCleanup(self.Rule._register_hook)
        self.assertFalse(hasattr(model.edit_followers, 'myndaris_email_original'))

    def test_colleague_without_rights_can_work_with_emails_stopped(self):
        self._switch_off('assigned_other')
        document = self.document.with_user(self.ana)
        self.assertEqual(self._sent_to(lambda: document.write({'user_id': self.luis.id})), [])
        self.assertEqual(self.Stopped.search_count([]), 1)

    def test_old_lines_of_the_log_are_deleted(self):
        self._pause()
        self.template.send_mail(self.document.id)
        with freeze_time(fields.Datetime.now() + timedelta(days=80)):
            self.Stopped._gc_stopped()
            self.assertTrue(self.Stopped.search([]))
        self.env['ir.config_parameter'].set_param('myndaris_email_control.log_days', '30')
        with freeze_time(fields.Datetime.now() + timedelta(days=80)):
            self.Stopped._gc_stopped()
            self.assertFalse(self.Stopped.search([]))
