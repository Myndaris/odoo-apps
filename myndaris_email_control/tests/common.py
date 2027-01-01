from datetime import timedelta

from odoo import fields
from odoo.addons.mail.tests.common import MailCommon, mail_new_test_user


class EmailControlCommon(MailCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context={**cls.env.context, 'lang': 'en_US'})
        cls.Rule = cls.env['myndaris.email.rule']
        cls.Stopped = cls.env['myndaris.email.stopped']
        cls.company = cls.env.company
        cls.ana = mail_new_test_user(
            cls.env, login='ana_email_control', name="Ana López", email='ana@example.com', groups='base.group_user,base.group_partner_manager',
            notification_type='email')
        cls.luis = mail_new_test_user(
            cls.env, login='luis_email_control', name="Luis Gil", email='luis@example.com', groups='base.group_user',
            notification_type='email')
        cls.customer = cls.env['res.partner'].create({'name': "Clara Ruiz", 'email': 'clara@example.net'})
        cls.document = cls.env['res.partner'].create({'name': "Garden project", 'company_id': cls.company.id})
        cls.template = cls.env['mail.template'].create({
            'name': "Your order is ready",
            'model_id': cls.env['ir.model']._get_id('res.partner'),
            'subject': "Ready: {{ object.name }}",
            'body_html': '<p>Secret text</p>',
            'email_from': 'shop@example.com',
            'use_default_to': False,
            'email_to': 'clara@example.net',
        })

    @classmethod
    def _rule(cls, code):
        return cls.Rule.search([('code', '=', code)])

    @classmethod
    def _switch_off(cls, code):
        rule = cls._rule(code)
        rule.enabled = False
        return rule

    @classmethod
    def _pause(cls, days=1):
        cls.env['myndaris.email.pause'].create({'until': fields.Datetime.now() + timedelta(days=days)}).action_pause()

    def _sent_to(self, function):
        """Run something and return the addresses that get an email, sorted."""
        with self.mock_mail_gateway():
            function()
            self.flush_tracking()
            self.env['mail.mail'].sudo().flush_model()
        addresses = set()
        for mail in self._new_mails.exists().filtered(lambda mail: mail.state != 'cancel'):
            addresses.update(mail.recipient_ids.mapped('email'))
            addresses.add(mail.email_to)
        for mail in self._mails:
            addresses.update(mail['email_to'])
        return sorted({address.split('<')[-1].strip('>') for address in addresses if address and not address.endswith('@False')})
