from odoo import models


class MailMail(models.Model):
    _inherit = 'mail.mail'

    def _postprocess_sent_message(self, *args, **kwargs):
        # Before the original method, because it deletes the emails.
        mails = self.filtered(lambda mail: mail.model == 'myndaris.data.update')
        if mails:
            self.env['myndaris.data.update']._on_mail_processed(
                mails, kwargs.get('failure_type'), kwargs.get('failure_reason'))
        return super()._postprocess_sent_message(*args, **kwargs)
