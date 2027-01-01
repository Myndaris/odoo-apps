from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import format_date, html2plaintext


class FormInboxReply(models.Model):
    _name = 'myndaris.form.inbox.reply'
    _description = "Automatic Reply"
    _order = 'name, id'

    name = fields.Char(required=True, translate=True, help="Only your team sees it.")
    company_id = fields.Many2one(
        comodel_name='res.company', index=True, help="Leave it empty to use this reply in all your companies.")
    subject = fields.Char(required=True, translate=True)
    body = fields.Html(string="Text", required=True, translate=True)
    include_copy = fields.Boolean(string="Include a copy of what was sent")

    @api.constrains('body')
    def _check_body(self):
        for reply in self:
            if not html2plaintext(reply.body or '').strip():
                raise ValidationError(_("Write the text of the automatic reply."))

    @api.ondelete(at_uninstall=False)
    def _unlink_except_in_use(self):
        # sudo: the reply can also be in use in another company.
        forms = self.env['myndaris.form.inbox.form'].sudo().search([
            ('reply_mode', '=', 'own'), ('reply_id', 'in', self.ids)])
        websites = self.env['website'].sudo().search([
            ('form_inbox_auto_reply', '=', True), ('form_inbox_reply_id', 'in', self.ids)])
        if forms or websites:
            raise UserError(_(
                "You cannot delete this reply because it is in use: %s", ', '.join((forms or websites).mapped('name'))))

    # === ACTION METHODS === #

    def action_send_test(self):
        """Send the reply to the current user, with sample answers."""
        self.ensure_one()
        user = self.env.user
        if not user.email:
            raise UserError(_("Write your e-mail address in your user preferences first."))
        Website = self.env['website']
        website = Website.search([('company_id', '=', self.env.company.id)], limit=1) or Website.search([], limit=1)
        answers = [
            {'label': _("Service"), 'value': _("Chosen option")},
            {'label': _("Date"), 'value': format_date(self.env, fields.Date.context_today(self))},
        ] if self.include_copy else []
        values = self._render_reply(
            website, self.env.lang, reference='MSG-00000', form_name=_("Contact us"), answers=answers)
        # sudo: users cannot create e-mails directly.
        self.env['mail.mail'].sudo().create({
            **values,
            'subject': _("[Test] %s", values['subject']),
            'email_from': self._get_email_from(website),
            'email_to': user.email,
            'auto_delete': True,
        }).send()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {'message': _("Test sent to %s", user.email), 'type': 'success'},
        }

    # === BUSINESS METHODS === #

    @api.model
    def _get_email_from(self, website):
        # sudo: OdooBot is only the last resort when the company has no e-mail address.
        return website.company_id.email_formatted or self.env.ref('base.partner_root').sudo().email_formatted

    def _render_reply(self, website, lang_code, reference, form_name, answers=()):
        """Write the e-mail in the language of the visitor.

        The text is always the one of the company: nothing that the visitor has typed can get in,
        except the answers that the caller has already checked.

        :return: the values of the e-mail
        :rtype: dict
        """
        self.ensure_one()
        company = website.company_id
        lang_code = lang_code or self.env.lang or 'en_US'
        reply = self.with_context(lang=lang_code, tz=company.partner_id.tz or self.env.context.get('tz'))
        today = format_date(reply.env, fields.Date.context_today(reply))
        subject, body = reply.subject, Markup(reply.body)
        for placeholder, value in (
            ('{reference}', reference),
            ('{date}', today),
            ('{form}', form_name),
            ('{company}', company.name),
        ):
            subject = subject.replace(placeholder, value)
            body = body.replace(placeholder, value)
        QWeb = reply.env['ir.qweb']
        body += QWeb._render(
            'myndaris_form_inbox.email_copy', {'answers': answers}, minimal_qcontext=True)
        return {
            'subject': ' '.join(subject.split()),
            # The conversation of the message shows the text without the design of the e-mail.
            'body': body,
            'body_html': QWeb._render('myndaris_form_inbox.email_automatic_reply', {
                'body': body,
                'company': company,
                'website': website,
                'base_url': website.get_base_url(),
                'lang': lang_code.replace('_', '-'),
            }, minimal_qcontext=True),
        }
