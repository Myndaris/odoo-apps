from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common import EmailControlCommon


@tagged('post_install', '-at_install')
class TestEmailPanel(EmailControlCommon):
    """The list of emails, the pause and who can use them."""

    def test_only_installed_apps_are_listed(self):
        rules = self.Rule.search([('available', '=', True)])
        self.assertIn(self._rule('activity_assigned'), rules)
        installed = self.env['ir.module.module']._installed()
        self.assertFalse(rules.filtered(lambda rule: rule.module not in installed))
        self.assertEqual(self._rule('stock_delivery').available, 'stock' in installed)
        self.assertEqual(rules + self.Rule.search([('available', '=', False)]), rules | self.Rule.search([]))

    def test_every_email_is_explained(self):
        for rule in self.Rule.search([('template_id', '=', False)]):
            self.assertTrue(rule.recipient_info and rule.moment, rule.code)
            recognised = rule.templates or rule.methods or rule.match or rule.module == 'mail'
            self.assertTrue(recognised, rule.code)

    def test_security_emails_have_no_switch(self):
        rule = self._rule('security_alert')
        with self.assertRaises(ValidationError):
            rule.enabled = False
        everything = self.Rule.search([])
        everything.action_switch_off()
        self.assertTrue(rule.enabled)
        self.assertFalse(self._rule('digest').enabled)
        everything.action_switch_on()
        self.assertFalse(everything.stopped_company_ids)

    def test_search_by_switch(self):
        rule = self._switch_off('activity_assigned')
        self.assertEqual(self.Rule.search([('enabled', '=', False)]), rule)
        self.assertNotIn(rule, self.Rule.search([('enabled', '=', True)]))

    def test_templates_of_other_apps_get_a_line(self):
        data = {'model': 'mail.template', 'module': 'mail', 'noupdate': True}
        user_template = self.template.copy({'name': "Welcome", 'model_id': self.env['ir.model']._get_id('res.users')})
        self.env['ir.model.data'].create([
            {**data, 'name': 'mail_template_email_control_order', 'res_id': self.template.id},
            {**data, 'name': 'mail_template_email_control_user', 'res_id': user_template.id},
        ])
        self.template.description = "Sent when the order is ready"
        action = self.Rule.action_open_panel()
        self.assertEqual(action['res_model'], 'myndaris.email.rule')
        rule = self.Rule.search([('template_id', '=', self.template.id)])
        self.assertEqual((rule.name, rule.moment), ("Your order is ready", "Sent when the order is ready"))
        self.assertEqual(rule.app_id, self._rule('activity_assigned').app_id)
        self.assertTrue(rule.available and rule.enabled and not rule.locked)
        self.assertTrue(self.Rule.search([('template_id', '=', user_template.id)]).locked)
        count = self.Rule.search_count([])
        self.Rule.action_open_panel()
        self.assertEqual(self.Rule.search_count([]), count)

        rule.enabled = False
        self.assertEqual(self._sent_to(lambda: self.template.send_mail(self.document.id)), [])
        self.assertEqual(self.Stopped.search([]).title, "Your order is ready")

    def test_preview_and_test_email(self):
        rule = self.Rule.create({
            'name': "Ready", 'code': 'test.ready', 'app_id': self._rule('digest').app_id.id, 'module': 'mail',
            'template_id': self.template.id,
        })
        rule.enabled = False
        self._pause()
        self.assertEqual(rule.action_preview()['context']['default_mail_template_id'], self.template.id)
        messages = self.env['res.partner'].search([], limit=1, order='id desc').message_ids
        with self.mock_mail_gateway():
            rule.with_user(self.user_admin).action_send_test()
        self.assertEqual(len(self._mails), 1)
        self.assertEqual(self._mails[0]['email_to'], [self.user_admin.email_formatted])
        self.assertIn("[Test] Ready: ", self._mails[0]['subject'])
        self.assertEqual(self.env['res.partner'].search([], limit=1, order='id desc').message_ids, messages)

    def test_figures_of_the_panel(self):
        before = self.Rule.get_panel_data()
        self.assertEqual((before['off'], before['stopped'], before['paused_until']), (0, 0, False))
        self._switch_off('activity_assigned')
        self._pause()
        self.template.send_mail(self.document.id)
        after = self.Rule.get_panel_data()
        self.assertEqual((after['total'], after['off'], after['stopped']), (before['total'], 1, 1))
        self.assertTrue(after['paused_until'])
        self.assertEqual(self._rule('activity_assigned').stopped_count, 0)

    def test_pause_until_a_date(self):
        Pause = self.env['myndaris.email.pause']
        with self.assertRaises(UserError):
            Pause.create({'until': fields.Datetime.now() - timedelta(hours=1)}).action_pause()
        other = self.env['res.company'].create({'name': "Second shop"})
        self._pause()
        self.assertTrue(self.company._myndaris_email_paused_until())
        self.assertFalse(other._myndaris_email_paused_until())
        self.env['res.company'].action_myndaris_email_resume()
        self.assertFalse(self.company._myndaris_email_paused_until())
        self.assertTrue(self.Rule._is_idle())

    def test_only_administrators_decide(self):
        rule = self._rule('activity_assigned')
        for number, function in enumerate((
            lambda: rule.with_user(self.ana).write({'enabled': False}),
            lambda: self.Rule.with_user(self.ana).get_panel_data(),
            lambda: self.Rule.with_user(self.ana).action_open_panel(),
            lambda: self.env['myndaris.email.pause'].with_user(self.ana).create({}),
            lambda: self.env['res.company'].with_user(self.ana).action_myndaris_email_resume(),
            lambda: self.Stopped.with_user(self.ana).search([]),
        )):
            with self.subTest(number=number), self.assertRaises(AccessError):
                function()
        self.assertTrue(rule.enabled)

    def test_document_of_the_log(self):
        self._pause()
        self.document.message_subscribe(partner_ids=self.customer.ids)
        self.document.message_post(body="News", message_type='notification', subtype_xmlid='mail.mt_comment')
        log = self.Stopped.search([])
        self.assertEqual(log.action_open_document()['res_id'], self.document.id)
        self.document.unlink()
        log.invalidate_recordset()
        self.assertEqual(log.document_name, "Contact (deleted)")
        with self.assertRaises(UserError):
            log.action_open_document()
