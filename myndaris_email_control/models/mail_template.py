from odoo import models

from .origin import mark, unmark


class MailTemplate(models.Model):
    _inherit = 'mail.template'

    def send_mail_batch(self, res_ids, **kwargs):
        template = mark(self, 'template', self.id)
        mails = unmark(super(MailTemplate, template).send_mail_batch(res_ids, **kwargs), self.env)
        if not self.env['myndaris.email.rule']._is_idle():
            # Odoo adds the files that it generates after creating the emails, also to the stopped ones
            stopped = self.env['myndaris.email.stopped'].sudo().search([('mail_id', 'in', mails.ids)])
            stopped.mail_id.attachment_ids.unlink()
        return mails
