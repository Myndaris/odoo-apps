from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import email_normalize, format_date

from ..models.testimonial_request import DAYS_BETWEEN_REQUESTS

MAX_RECIPIENTS = 100


class TestimonialAsk(models.TransientModel):
    _name = 'myndaris.testimonial.ask'
    _description = "Ask for a Testimonial"

    partner_ids = fields.Many2many('res.partner', string="Contacts", required=True)
    source_model = fields.Char(readonly=True)
    source_ids = fields.Json(readonly=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    website_id = fields.Many2one(
        'website', compute='_compute_website_id', store=True, readonly=False, precompute=True,
        domain="[('company_id', '=', company_id)]")
    is_website_missing = fields.Boolean(compute='_compute_is_website_missing')
    tag_ids = fields.Many2many(
        'myndaris.testimonial.tag', string="Tags", help="The service or product that the testimonial is about.")
    subject = fields.Char(compute='_compute_texts', store=True, readonly=False, required=True, precompute=True)
    message = fields.Text(compute='_compute_texts', store=True, readonly=False, required=True, precompute=True)
    text_lang = fields.Char(compute='_compute_texts', store=True, precompute=True)
    reminder_days = fields.Integer(
        string="Reminder After", compute='_compute_reminder_days', store=True, readonly=False, precompute=True,
        help="One reminder if there is no answer, and never another one. 0 for no reminder.")
    skipped = fields.Text(compute='_compute_recipients')
    recipient_count = fields.Integer(compute='_compute_recipients')
    unproved = fields.Char(compute='_compute_recipients')
    is_customer_confirmed = fields.Boolean(string="I confirm that they are customers of our company")

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        model, ids = self.env.context.get('active_model'), self.env.context.get('active_ids') or []
        if values.get('partner_ids') or not model or not ids:
            return values
        records = self.env[model].browse(ids)
        if model == 'res.partner':
            partners = records
        elif 'partner_id' in records._fields:
            if model == 'account.move' and any(record.move_type != 'out_invoice' for record in records):
                raise UserError(_("Choose customer invoices to ask for a testimonial."))
            partners = records.partner_id
            values.update({'source_model': model, 'source_ids': records.ids})
            companies = records.company_id if 'company_id' in records._fields else self.env['res.company']
            if len(companies) > 1:
                raise UserError(_("Choose documents of only one company."))
            if companies:
                values['company_id'] = companies.id
            if not partners:
                raise UserError(_("This document has no customer. Choose one to ask for a testimonial."))
        else:
            return values
        values['partner_ids'] = [(6, 0, partners.ids)]
        return values

    @api.depends('company_id')
    def _compute_website_id(self):
        for wizard in self:
            wizard.website_id = wizard._find_website()

    @api.depends('company_id')
    def _compute_is_website_missing(self):
        for wizard in self:
            wizard.is_website_missing = not wizard._find_website()

    @api.depends('website_id')
    def _compute_reminder_days(self):
        for wizard in self:
            wizard.reminder_days = (wizard.website_id or self._get_any_website()).myndaris_testimonial_reminder_days

    @api.depends('website_id', 'company_id')
    def _compute_texts(self):
        for wizard in self:
            partner = wizard.partner_ids[:1] if len(wizard.partner_ids) == 1 else wizard.partner_ids.browse()
            lang = partner.lang or self.env.lang
            wizard.update({**wizard._get_default_texts(lang), 'text_lang': lang})

    @api.depends('partner_ids', 'company_id', 'source_ids')
    def _compute_recipients(self):
        for wizard in self:
            recipients, skipped = wizard._get_recipients()
            unproved = [partner.name or email for partner, email in recipients if not wizard._find_document(partner)]
            wizard.recipient_count = len(recipients)
            wizard.skipped = '\n'.join(skipped)
            wizard.unproved = ', '.join(unproved[:10]) + ('…' if len(unproved) > 10 else '')

    def _find_website(self):
        return self.env['website'].search([('company_id', '=', self.company_id.id)], limit=1)

    @api.model
    def _get_any_website(self):
        return self.env['website'].search([], limit=1)

    def _get_default_texts(self, lang):
        """ Return the subject and the message of the email in that language. """
        wizard = self.with_context(lang=lang)
        website = wizard.website_id or wizard._get_any_website()
        return {
            'subject': wizard.env._("How was your experience with %s?", wizard.company_id.name),
            'message': website._get_myndaris_testimonial_message(),
        }

    def _get_recipients(self):
        """ Return who can receive the email, and why the others cannot.

        :rtype: tuple(list(tuple(res.partner, str)), list(str))
        """
        self.ensure_one()
        Request = self.env['myndaris.testimonial.request']
        recipients, skipped, seen = [], [], set()
        for partner in self.partner_ids._origin:
            name = partner.name or partner.email or ''
            email = email_normalize(partner.email)
            if not email:
                skipped.append(_("%s: has no valid email address", name))
            elif Request._is_opted_out(email):
                skipped.append(_("%s: does not want to be asked for testimonials", name))
            elif recent := Request._get_recent_request(email, self.company_id):
                skipped.append(_(
                    "%(name)s: was already asked on %(date)s. You can ask again after %(days)s days",
                    name=name, date=format_date(self.env, recent.create_date), days=DAYS_BETWEEN_REQUESTS))
            elif email not in seen:
                seen.add(email)
                recipients.append((partner, email))
        return recipients, skipped

    def _get_source(self, partner):
        """ Return the order, invoice or project of the contact from which this window was opened. """
        if not self.source_model or not self.source_ids:
            return None
        records = self.env[self.source_model].browse(self.source_ids).exists()
        return records.filtered(lambda record: record.partner_id == partner)[:1] or None

    def _find_document(self, partner):
        return self.env['myndaris.testimonial.request']._find_customer_document(
            partner, self.company_id, self._get_source(partner))

    def action_send(self):
        self.ensure_one()
        if self.is_website_missing:
            raise UserError(_(
                "%s has no website in Odoo, so its testimonials could not be shown anywhere.", self.company_id.name))
        recipients, skipped = self._get_recipients()
        if not recipients:
            raise UserError('\n'.join([_("There is nobody to send it to."), *skipped]))
        if len(recipients) > MAX_RECIPIENTS:
            raise UserError(_("Choose %s contacts or fewer each time.", MAX_RECIPIENTS))
        defaults = self._get_default_texts(self.text_lang)
        requests = self.env['myndaris.testimonial.request']
        for partner, email in recipients:
            lang = partner.lang or self.env.lang
            # The texts that nobody has changed go in the language of each person.
            texts = {
                name: text if self[name] == defaults[name] else self[name]
                for name, text in self._get_default_texts(lang).items()}
            document = self._find_document(partner)
            source = self._get_source(partner)
            # sudo: who asks for testimonials cannot write the requests, only send them with this window.
            requests += requests.sudo().create({
                **texts,
                'partner_id': partner.id,
                'email': email,
                'lang': lang,
                'company_id': self.company_id.id,
                'website_id': self.website_id.id,
                'tag_ids': [(6, 0, self.tag_ids.ids)],
                'customer_proof': 'document' if document else 'employee' if self.is_customer_confirmed else False,
                'customer_document': requests.sudo(False)._get_document_name(document) if document else False,
                'source_model': source._name if source else False,
                'source_id': source.id if source else False,
                'reminder_date': fields.Date.context_today(self) + relativedelta(days=self.reminder_days)
                if self.reminder_days > 0 else False,
            })
            (source or partner).sudo()._message_log(body=_("Testimonial requested from %s.", partner.name or email))
        requests._send_mail('myndaris_testimonials.mail_template_testimonial_ask')
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'success',
                'title': _("Testimonials requested"),
                'message': _("Emails on their way: %s", len(requests)),
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }
