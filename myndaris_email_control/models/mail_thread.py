from odoo import models

from .origin import mark, replace, unmark


class MailThread(models.AbstractModel):
    _inherit = 'mail.thread'

    def _notify_thread_by_email(self, message, recipients_data, *args, **kwargs):
        """Leave out the people who must not receive an automatic email.

        The message stays in the document, and it says that their email was cancelled.
        """
        resending = kwargs.get('resend_existing')  # somebody retries what failed: it was already checked
        if not resending and not self.env['myndaris.email.rule']._is_idle():
            recipients_data = self._myndaris_email_filter(message, recipients_data)
        return super()._notify_thread_by_email(message, recipients_data, *args, **kwargs)

    def _myndaris_email_filter(self, message, recipients_data):
        Rule = self.env['myndaris.email.rule']
        message_sudo = message.sudo()
        model, res_id = message_sudo.model, message_sudo.res_id
        document = self.env[model].browse(res_id).exists() if model in self.env and res_id else False
        tracking = bool(message_sudo.tracking_value_ids)
        stopped, logs = [], []
        for external in (False, True):
            people = [data for data in recipients_data
                      if data['notif'] == 'email' and bool(data.get('share') or not data.get('id')) == external]
            if not people:
                continue
            users = self.env['res.users'].browse([data['uid'] for data in people if data.get('uid')])
            company = Rule._get_company(document, None if external else users)
            rule_id = Rule._find_rule(model, message_sudo.message_type, external=external, tracking=tracking)
            reason = Rule._reason_to_stop(rule_id, model, company, external)
            if reason:
                stopped += people
                logs.append({
                    'rule_id': rule_id,
                    'reason': reason,
                    'audience': 'external' if external else 'internal',
                    'recipient_count': len(people),
                    'res_model': model,
                    'res_id': res_id,
                    'company_id': company.id,
                })
        if not stopped:
            return recipients_data
        Rule._log_stopped(logs)
        self.env['mail.notification'].sudo().create([{
            'author_id': message_sudo.author_id.id,
            'mail_message_id': message.id,
            'notification_type': 'email',
            'notification_status': 'canceled',
            'is_read': True,
            'res_partner_id': data['id'],
        } for data in stopped])
        return [data for data in recipients_data if not any(data is other for other in stopped)]

    # ------------------------------------------------------------
    # Where each automatic message comes from
    # ------------------------------------------------------------

    def _message_track_post_template(self, changes):
        return super(MailThread, replace(self, 'stage'))._message_track_post_template(changes)

    def _message_auto_subscribe_notify(self, partner_ids, template):
        return super(MailThread, replace(self, 'assign'))._message_auto_subscribe_notify(partner_ids, template)

    def _routing_create_bounce_email(self, email_from, body_html, message, **mail_values):
        return super(MailThread, replace(self, 'bounce'))._routing_create_bounce_email(
            email_from, body_html, message, **mail_values)

    def message_post_with_source(self, source_ref, *args, **kwargs):
        thread = self._myndaris_email_mark_source(source_ref)
        return unmark(super(MailThread, thread).message_post_with_source(source_ref, *args, **kwargs), self.env)

    def message_mail_with_source(self, source_ref, *args, **kwargs):
        thread = self._myndaris_email_mark_source(source_ref)
        return unmark(super(MailThread, thread).message_mail_with_source(source_ref, *args, **kwargs), self.env)

    def _myndaris_email_mark_source(self, source_ref):
        """Remember the template of a message that a program sends."""
        template = self.env['mail.template']
        if isinstance(source_ref, str):
            template = self.env.ref(source_ref, raise_if_not_found=False)
        elif isinstance(source_ref, models.BaseModel):
            template = source_ref
        if template and template._name == 'mail.template':
            return mark(self, 'template', template.id)
        return self
