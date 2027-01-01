from odoo import models

from ..tools.pdf_content import is_without_styles


class MailMail(models.Model):
    _inherit = 'mail.mail'

    def send(self, auto_commit=False, raise_exception=False, post_send_callback=None):
        stopped = self._myndaris_check_pdfs()
        if stopped and post_send_callback:
            post_send_callback(stopped.ids)
        return super(MailMail, self - stopped).send(
            auto_commit=auto_commit, raise_exception=raise_exception, post_send_callback=post_send_callback)

    def _myndaris_check_pdfs(self):
        """Look for PDF files without design in the emails about to be sent. Return the emails that must not leave."""
        Incident = self.env['myndaris.pdf.incident']
        protection = Incident._get_protection()
        stopped = self.browse()
        if protection == 'off':
            return stopped
        known = {}
        for mail in self:
            if mail.state != 'outgoing':
                continue
            faulty = mail.sudo().attachment_ids.filtered(lambda file: self._myndaris_is_faulty(file, known))
            if not faulty:
                continue
            if mail.model and mail.res_id:
                Incident._log(mail.model, [mail.res_id], email_state='stopped' if protection == 'stop' else 'sent')
            if protection == 'stop':
                stopped += mail
                mail._myndaris_stop(faulty)
        return stopped

    def _myndaris_is_faulty(self, attachment, known):
        if attachment.mimetype != 'application/pdf':
            return False
        if attachment.checksum not in known:
            known[attachment.checksum] = is_without_styles(attachment.raw.content)
        return known[attachment.checksum]

    def _myndaris_stop(self, faulty):
        """Leave the email as failed, as Odoo does with any other problem: the sender sees it in the conversation."""
        reason = self.env._(
            "PDF Print Checkup stopped this email because %(files)s came out without its design. An administrator has to solve "
            "the cause in Settings > Check my PDFs, open \"Documents without Design\" there, select this document and press "
            "\"Delete the Files without Design\". Then send it again.",
            files=', '.join(faulty.mapped('name')),
        )
        self.write({'state': 'exception', 'failure_type': 'unknown', 'failure_reason': reason})
        self._postprocess_sent_message(success_pids=[], success_emails=[], failure_reason=reason, failure_type='unknown')
