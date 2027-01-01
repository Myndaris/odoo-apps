from odoo import _, api, models
from odoo.exceptions import UserError
from odoo.http import request
from odoo.tools.mail import email_normalize_all

from .origin import PERSON, get_origin, replace

# What a stopped email loses: its content and the link with its document
EMPTIED_FIELDS = ('subject', 'body', 'body_html', 'attachment_ids', 'model', 'res_id', 'is_notification')


class MailMail(models.Model):
    _inherit = 'mail.mail'

    @api.model_create_multi
    def create(self, vals_list):
        """Cancel the automatic emails that must not be sent.

        They are still created, empty and cancelled, because the app that sends them may need them afterwards, also
        to know who the recipients were. They are deleted by the daily cleaning.
        """
        Rule = self.env['myndaris.email.rule']
        if Rule._is_idle():
            return super().create(vals_list)
        logs = {}
        vals_list = list(vals_list)
        for index, vals in enumerate(vals_list):
            # Notifications of a message were already checked when choosing their recipients
            if vals.get('mail_message_id') or vals.get('state', 'outgoing') != 'outgoing':
                continue
            log = self._myndaris_email_check(vals)
            if log:
                logs[index] = log
                vals_list[index] = {
                    **vals,
                    'state': 'cancel',
                    'failure_reason': _("Stopped by Automatic Email Control."),
                    **dict.fromkeys(EMPTIED_FIELDS, False),
                }
        mails = super().create(vals_list)
        Rule._log_stopped([{**log, 'mail_id': mails[index].id} for index, log in logs.items()])
        return mails

    def web_save(self, *args, **kwargs):
        """An email written by hand in the list of emails was written by a person."""
        return super(MailMail, replace(self, PERSON)).web_save(*args, **kwargs)

    def send(self, *args, **kwargs):
        """Leave out the cancelled ones: without a mail server, Odoo would mark them as failed."""
        return super(MailMail, self.filtered(lambda mail: mail.state != 'cancel')).send(*args, **kwargs)

    def mark_outgoing(self):
        if self.env['myndaris.email.stopped'].sudo().search_count([('mail_id', 'in', self.ids)], limit=1):
            raise UserError(_("Automatic Email Control stopped this email and did not keep its content. Send it again from its document."))
        return super().mark_outgoing()

    @api.model
    def _myndaris_email_check(self, vals):
        """Return the values of the log if the email must be stopped, False if it must be sent."""
        if get_origin(self.env) is None and request and '/website/form/' in request.httprequest.path:
            return False  # what a visitor writes in a form of the website
        Rule = self.env['myndaris.email.rule']
        model, res_id = vals.get('model'), vals.get('res_id')
        rule_id = Rule._find_rule(model)
        if rule_id is None:
            return False
        record = self.env[model].browse(res_id).exists() if model in self.env and res_id else False
        external, count, colleagues = self._myndaris_email_recipients(vals)
        if not count:
            return False
        company = Rule._get_company(record, None if external else colleagues)
        reason = Rule._reason_to_stop(rule_id, model, company, external)
        return reason and {
            'rule_id': rule_id,
            'reason': reason,
            'audience': 'external' if external else 'internal',
            'recipient_count': count,
            'res_model': model,
            'res_id': res_id,
            'company_id': company.id,
        }

    @api.model
    def _myndaris_email_recipients(self, vals):
        """Say if somebody outside the company receives the email, how many people do and which users they are."""
        partner_ids = set()
        for command in [*(vals.get('recipient_ids') or []), *(vals.get('recipient_cc_ids') or [])]:
            if isinstance(command, int):
                partner_ids.add(command)
            elif command[0] == 4:
                partner_ids.add(command[1])
            elif command[0] == 6:
                partner_ids.update(command[2])
        partners = self.env['res.partner'].sudo().browse(partner_ids)
        emails = set(email_normalize_all(f"{vals.get('email_to') or ''},{vals.get('email_cc') or ''}"))
        colleagues = self.env['res.users'].sudo().search([
            ('share', '=', False), '|', ('partner_id', 'in', partners.ids), ('email_normalized', 'in', list(emails)),
        ])
        own = set(colleagues.mapped('email_normalized'))
        if emails - own:
            for company in self.env['res.company'].sudo().search([]):
                own.update(email_normalize_all(f"{company.email or ''},{company.catchall_email or ''}"))
        external = any(partner.partner_share for partner in partners) or bool(emails - own)
        return external, len(partners) + len(emails), colleagues
