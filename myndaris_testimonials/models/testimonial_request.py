from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import plaintext2html

# The same person is not asked again during these days.
DAYS_BETWEEN_REQUESTS = 90
# Records that prove that a contact is a customer, if their apps are installed.
CUSTOMER_DOCUMENTS = {
    'sale.order': [('state', '=', 'sale')],
    'account.move': [('move_type', '=', 'out_invoice'), ('state', '=', 'posted')],
    'pos.order': [('state', 'not in', ('draft', 'cancel'))],
    'project.project': [],
}


class TestimonialRequest(models.Model):
    _name = 'myndaris.testimonial.request'
    _inherit = ['myndaris.testimonial.link.mixin']
    _description = "Testimonial Request"
    _order = 'id desc'
    _link_kind = 'request'

    partner_id = fields.Many2one(
        'res.partner', string="Contact", readonly=True, index=True, ondelete='set null')
    email = fields.Char(required=True, readonly=True)
    lang = fields.Char(string="Language", readonly=True)
    company_id = fields.Many2one('res.company', string="Company", required=True, readonly=True, index=True)
    website_id = fields.Many2one('website', readonly=True, ondelete='set null')
    state = fields.Selection([
        ('sent', "Waiting for an answer"),
        ('answered', "Answered"),
        ('declined', "Does not want to answer"),
    ], string="Status", required=True, readonly=True, default='sent', index=True)
    subject = fields.Char(readonly=True)
    message = fields.Text(readonly=True)
    tag_ids = fields.Many2many('myndaris.testimonial.tag', string="Tags", readonly=True)
    customer_proof = fields.Selection([
        ('document', "An order, an invoice or a project"),
        ('employee', "An employee confirmed it"),
    ], string="How We Know It Is a Customer", readonly=True,
        help="Without it, the testimonial is not shown as written by a verified customer.")
    customer_document = fields.Char(readonly=True)
    source_model = fields.Char(readonly=True)
    source_id = fields.Many2oneReference(model_field='source_model', readonly=True)
    reminder_date = fields.Date(string="Reminder On", readonly=True)
    reminded_on = fields.Datetime(string="Reminded On", readonly=True)
    testimonial_ids = fields.One2many('myndaris.testimonial', 'request_id', string="Testimonial")
    mail_error = fields.Char(string="Problem With the Email", compute='_compute_mail_error')

    @api.depends('partner_id', 'email')
    def _compute_display_name(self):
        for request in self:
            request.display_name = request.partner_id.name or request.email

    def _compute_mail_error(self):
        # sudo: employees have no access to the outgoing emails, and they only see here why one has failed.
        mails = self.env['mail.mail'].sudo().search(
            [('model', '=', self._name), ('res_id', 'in', self.ids), ('state', '=', 'exception')])
        errors = {mail.res_id: mail.failure_reason or _("The email server has not accepted it.") for mail in mails}
        for request in self:
            request.mail_error = errors.get(request.id, False)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_answered(self):
        if not self.env.su and any(
                testimonial.state != 'withdrawn' or testimonial.withdrawn_by == 'company'
                for testimonial in self.testimonial_ids):
            raise UserError(_(
                "The person changes or withdraws the testimonial with the link of this request, so it cannot be deleted."))

    def unlink(self):
        # sudo: those who manage the testimonials have no access to the outgoing emails.
        self.env['mail.mail'].sudo().search([('model', '=', self._name), ('res_id', 'in', self.ids)]).unlink()
        return super().unlink()

    # === CUSTOMERS === #

    @api.model
    def _find_customer_document(self, partner, company, source=None):
        """ Look for an order, an invoice or a project that proves that the contact is a customer of the company.

        :param source: the record from which the testimonial is asked for, which goes first
        :return: the record, sudoed, or None
        """
        # sudo: who asks for testimonials may have no access to these apps. Only the name of the document is kept, and
        # only if that person can read it.
        domain = [
            ('partner_id', 'child_of', partner.commercial_partner_id.id), ('company_id', 'in', (company.id, False))]
        if source and source._name in CUSTOMER_DOCUMENTS:
            if source.sudo().filtered_domain([*domain, *CUSTOMER_DOCUMENTS[source._name]]):
                return source.sudo()
        for model, model_domain in CUSTOMER_DOCUMENTS.items():
            if model in self.env:
                document = self.env[model].sudo().search([*domain, *model_domain], order='id desc', limit=1)
                if document:
                    return document
        return None

    @api.model
    def _get_document_name(self, document):
        document = document.sudo(False)
        if document._name == 'account.move':
            kind = _("Customer invoice")
        else:
            kind = self.env['ir.model']._get(document._name).name
        return f'{kind}: {document.display_name}' if document.has_access('read') else kind

    @api.model
    def _get_recent_request(self, email, company):
        """ Return the request that stops another one to the same address. """
        limit = fields.Datetime.now() - timedelta(days=DAYS_BETWEEN_REQUESTS)
        return self.search(
            [('email', '=', email), ('company_id', '=', company.id), ('create_date', '>', limit)], limit=1)

    @api.model
    def _is_opted_out(self, email):
        # sudo: the contact that said no can be one that this employee does not see.
        return bool(self.env['res.partner'].sudo().with_context(active_test=False).search_count(
            [('email_normalized', '=', email), ('myndaris_testimonial_optout', '=', True)], limit=1))

    def action_open_source(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': self.source_model,
            'res_id': self.source_id,
            'view_mode': 'form',
        }

    def action_open_testimonial(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'myndaris.testimonial',
            'res_id': self.testimonial_ids.id,
            'view_mode': 'form',
        }

    # === EMAILS === #

    def _get_message_html(self):
        self.ensure_one()
        return plaintext2html(self.message or '')

    def _send_mail(self, template_xmlid):
        for request in self:
            # The recipient never depends on the changes that somebody makes in the template.
            mail_id = self.env.ref(template_xmlid).sudo().send_mail(
                request.id, email_values={
                    'email_to': request.email, 'recipient_ids': [], 'email_cc': False, 'recipient_cc_ids': []})
            # Who reads the request reads its messages too: the private link stays only in the outgoing email.
            self.env['mail.mail'].sudo().browse(mail_id).mail_message_id.body = False
        self._start_mail_queue()

    @api.model
    def _start_mail_queue(self):
        cron = self.env.ref('mail.ir_cron_mail_scheduler_action', raise_if_not_found=False)
        if cron:
            cron.sudo()._trigger()

    def action_send_again(self):
        """ Try again with the emails that could not be sent. """
        self.check_access('read')
        mails = self.env['mail.mail'].sudo().search(
            [('model', '=', self._name), ('res_id', 'in', self.ids), ('state', '=', 'exception')])
        mails.mark_outgoing()
        self._start_mail_queue()

    def action_stop_reminder(self):
        self.check_access('read')
        # sudo: the requests are only written by the code.
        self.sudo().reminder_date = False

    def _decline(self):
        """ The person does not want to be asked. """
        self.ensure_one()
        if self.state == 'sent':
            self.write({'state': 'declined', 'reminder_date': False})
        self.env['res.partner'].with_context(active_test=False).search(
            [('email_normalized', '=', self.email)]).myndaris_testimonial_optout = True

    @api.model
    def _send_reminders(self):
        """ Send the only reminder of the requests without answer. """
        requests = self.search([
            ('state', '=', 'sent'), ('reminded_on', '=', False), ('reminder_date', '<=', fields.Date.today())], limit=500)
        requests = requests.filtered(lambda request: not self._is_opted_out(request.email))
        requests.reminded_on = fields.Datetime.now()
        requests._send_mail('myndaris_testimonials.mail_template_testimonial_reminder')

    # === CLEANING === #

    @api.model
    def _delete_old(self):
        """ Delete the requests that nobody has answered, after the months chosen in the website. """
        today = fields.Datetime.now()
        requests = self.search(
            [('testimonial_ids', '=', False), ('create_date', '<', today - relativedelta(months=1))])

        def is_old(request):
            months = request._get_website().myndaris_testimonial_retention_months
            return months and request.create_date < today - relativedelta(months=months)

        requests.filtered(is_old).unlink()
