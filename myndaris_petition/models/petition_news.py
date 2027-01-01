from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools.translate import html_translate

SIGNATURES_PER_BATCH = 200


class PetitionNews(models.Model):
    _name = 'myndaris.petition.news'
    _description = "Petition News"
    _order = 'date desc, id desc'

    petition_id = fields.Many2one('myndaris.petition', required=True, index=True, ondelete='cascade')
    name = fields.Char(string="Title", required=True, translate=True)
    date = fields.Date(required=True, default=fields.Date.context_today)
    body = fields.Html(string="Text", translate=html_translate)
    is_published = fields.Boolean(string="On the Website", default=True)

    mail_state = fields.Selection([
        ('none', "Not sent"),
        ('sending', "Being sent"),
        ('sent', "Sent"),
    ], string="Email", required=True, readonly=True, default='none', copy=False)
    mail_count = fields.Integer(string="Emails", readonly=True, copy=False)
    # The signatures are taken in order: this is the last one that already has its email.
    last_signature_id = fields.Integer(readonly=True, copy=False)

    def _get_recipients_domain(self):
        self.ensure_one()
        return [
            ('petition_id', '=', self.petition_id.id), ('state', '=', 'confirmed'), ('wants_news', '=', True),
            ('email', '!=', False), ('id', '>', self.last_signature_id)]

    def action_send(self):
        """ Send the news, in the background, to the signers who asked for them. """
        self.ensure_one()
        Signature = self.env['myndaris.petition.signature']
        Signature.check_access('read')
        self.check_access('write')
        if self.mail_state != 'none':
            raise UserError(_("This news has already been sent."))
        if not self.is_published or not self.petition_id.is_published:
            raise UserError(_("Publish the petition and the news first: the email has a link to them."))
        count = Signature.search_count(self._get_recipients_domain())
        if not count:
            raise UserError(_("None of the signers has asked to receive the news by email yet."))
        self.mail_state = 'sending'
        self.env.ref('myndaris_petition.ir_cron_petition_send_news').sudo()._trigger()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'success',
                'message': _("Emails on their way: %s.", count),
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }

    @api.model
    def _cron_send_news(self):
        """ Create the emails in batches. Each batch is saved, so that nobody receives the same news twice. """
        template = self.env.ref('myndaris_petition.mail_template_petition_news')
        Signature = self.env['myndaris.petition.signature']
        for news in self.search([('mail_state', '=', 'sending')], order='id'):
            while signatures := Signature.search(
                    news._get_recipients_domain(), order='id', limit=SIGNATURES_PER_BATCH):
                template.with_context(myndaris_petition_news_id=news.id).send_mail_batch(signatures.ids)
                news.last_signature_id = signatures[-1].id
                news.mail_count += len(signatures)
                Signature._start_mail_queue()
                if not self._save_progress(len(signatures), Signature.search_count(news._get_recipients_domain())):
                    return
            news.mail_state = 'sent'
        self._save_progress(0, 0)

    @api.model
    def _save_progress(self, done, remaining):
        """ Return whether there is time to continue. """
        return self.env['ir.cron']._commit_progress(done, remaining=remaining)
