from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import html2plaintext


class FormInboxAnswer(models.TransientModel):
    _name = 'myndaris.form.inbox.answer'
    _description = "Reply to a Form Message"

    message_id = fields.Many2one(
        comodel_name='myndaris.form.inbox.message', string="Form Message", required=True, ondelete='cascade')
    email = fields.Char(string="To", related='message_id.email')
    subject = fields.Char(compute='_compute_subject', store=True, precompute=True, readonly=False, required=True)
    body = fields.Html(string="Message")
    quote_message = fields.Boolean(string="Add the message of the visitor below", default=True)
    attachment_ids = fields.Many2many(comodel_name='ir.attachment', string="Attach files")

    @api.depends('message_id')
    def _compute_subject(self):
        for answer in self:
            message = answer.message_id.with_context(lang=answer.message_id.lang or self.env.lang)
            answer.subject = message.env._(
                "Re: %s", message.subject or message._get_public_form_name()
                or message.env._("Your message %s", message.reference))

    def action_send(self):
        self.ensure_one()
        if not html2plaintext(self.body or '').strip():
            raise UserError(_("Write your reply first."))
        message = self.message_id
        body = Markup(self.body)
        if self.quote_message:
            body += self.env['ir.qweb'].with_context(lang=message.lang or self.env.lang)._render(
                'myndaris_form_inbox.message_quote', {'message': message}, minimal_qcontext=True)
        # sudo: only the files that this user has just uploaded, so that the rest of the team can open them.
        self.attachment_ids.sudo().filtered(
            lambda attachment: not attachment.res_id and attachment.create_uid == self.env.user
        ).write({'res_model': message._name, 'res_id': message.id})
        message.partner_id = message.partner_id or self._get_contact()
        message.message_post(
            subject=self.subject,
            body=body,
            partner_ids=message.partner_id.ids,
            attachment_ids=self.attachment_ids.ids,
            message_type='comment',
            subtype_xmlid='mail.mt_comment',
        )
        return {'type': 'ir.actions.act_window_close'}

    def _get_contact(self):
        """Return the contact with the address of the visitor. It is created if there is none."""
        message = self.message_id
        # sudo: Odoo sends the replies to contacts, and who answers may not manage them.
        Partner = self.env['res.partner'].sudo()
        return Partner.search([
            ('email_normalized', '=', message.email), ('company_id', 'in', (False, message.company_id.id)),
        ], limit=1) or Partner.create({
            'name': message.name or message.email,
            'email': message.email,
            'phone': message.phone,
            'lang': message.lang or self.env.lang,
        })
