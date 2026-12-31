import logging

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class MyndarisCalculatorRequest(models.Model):
    """ What a visitor sends from a calculator: contact details, answers and results. """
    _name = 'myndaris.calculator.request'
    _description = "Calculator Request"
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    name = fields.Char("Contact Name", required=True)
    email = fields.Char(required=True)
    message = fields.Text()
    calculator_id = fields.Many2one('myndaris.calculator', ondelete='set null', index=True, readonly=True)
    website_id = fields.Many2one('website', ondelete='cascade', index=True, readonly=True)
    company_id = fields.Many2one('res.company', ondelete='cascade', index=True, readonly=True)
    user_id = fields.Many2one('res.users', string="Responsible", domain=[('share', '=', False)], index=True, tracking=True)
    state = fields.Selection([
        ('new', "New"),
        ('contacted', "Contacted"),
        ('closed', "Closed"),
    ], string="Status", required=True, default='new', index=True, tracking=True, group_expand=True)
    result = fields.Char(readonly=True, help="The main result that the visitor saw.")
    details = fields.Html("Answers and Results", readonly=True)
    crm_lead_id = fields.Integer("Opportunity ID", readonly=True, copy=False)
    has_opportunity = fields.Boolean(compute='_compute_has_opportunity')

    def _compute_has_opportunity(self):
        # The CRM app is not a dependency: it may be missing, or have been uninstalled.
        Lead = self.env.get('crm.lead')
        can_read = Lead is not None and Lead.has_access('read')
        # The lost opportunities are archived.
        leads = Lead.with_context(active_test=False).search(
            [('id', 'in', self.mapped('crm_lead_id'))]) if can_read else None
        for request in self:
            request.has_opportunity = bool(leads) and request.crm_lead_id in leads.ids

    def action_view_opportunity(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'crm.lead',
            'res_id': self.crm_lead_id,
            'view_mode': 'form',
        }

    def _message_get_suggested_recipients(self):
        recipients = super()._message_get_suggested_recipients()
        if self.email:
            self._message_add_suggested_recipient(recipients, email=self.email, reason=self.env._("Contact"))
        return recipients

    # === SENT FROM THE WEBSITE === #

    @api.model
    def _submit(self, calculator, contact, inputs, website):
        """ Save the request of a visitor, tell the responsible user and create the opportunity.

        :param myndaris.calculator calculator: sudoed
        :param dict contact: name, email and message, already checked
        :param dict inputs: what the visitor wrote or chose, already checked
        :param website website: sudoed
        """
        user = calculator.user_id
        # The company reads the request in its own language, not in the one of the visitor.
        calculator = calculator.with_context(lang=user.lang or website.default_lang_id.code)
        calculation = calculator._calculate(inputs)
        shown = [(result, result._format_result(number)) for result, number in calculation['results']]
        main_texts = [text for result, text in shown if result.display == 'main']
        details = calculator.env['ir.qweb']._render('myndaris_calculator.request_details', {
            'answers': [(field.label, text) for field, text in calculation['answers']],
            'results': [(result.label, text) for result, text in shown],
        })
        # Visitors with a portal account must not follow the internal conversation about their request.
        request = self.with_context(
            mail_auto_subscribe_no_notify=True, mail_create_nosubscribe=True, mail_post_autofollow=False,
        ).create({
            **contact,
            'calculator_id': calculator.id,
            'website_id': website.id,
            'company_id': website.company_id.id,
            'user_id': user.id,
            'result': (main_texts or [text for result, text in shown if result.display == 'normal'] or [False])[0],
            'details': details,
        })
        request._notify_responsible(calculator)
        if calculator.create_opportunity and 'crm.lead' in self.env:
            request._create_opportunity(calculator)
        return request

    def _notify_responsible(self, calculator):
        """ Send the request to the responsible user, and to nobody else: the visitor gets no email,
        so nobody can use the form to write to other people. """
        self.ensure_one()
        partner = self.user_id.partner_id
        if not partner:
            return
        self.message_post(
            author_id=self.env.ref('base.partner_root').id,
            subject=calculator.env._("New request: %s", calculator.name),
            body=self._render_summary(calculator),
            partner_ids=partner.ids,
            subtype_xmlid='mail.mt_note',
        )

    def _create_opportunity(self, calculator):
        """ Create the opportunity in the CRM app. If it fails, the request is not lost. """
        self.ensure_one()
        user = self.user_id if self.company_id in self.user_id.company_ids else self.env['res.users']
        try:
            with self.env.cr.savepoint():
                # The responsible user already receives the request.
                lead = self.env['crm.lead'].create({
                    'type': 'opportunity',
                    'name': f'{calculator.name}: {self.name}',
                    'contact_name': self.name,
                    'email_from': self.email,
                    'description': self._render_summary(calculator),
                    'company_id': self.company_id.id,
                    'user_id': user.id,
                })
        except Exception:
            _logger.exception("The opportunity of the calculator request %s could not be created", self.id)
        else:
            self.crm_lead_id = lead.id

    def _render_summary(self, calculator):
        return calculator.env['ir.qweb']._render('myndaris_calculator.request_summary', {'record': self})

    # === CLEANING === #

    @api.autovacuum
    def _gc_old_requests(self):
        """ Delete the personal data that is no longer needed, as chosen in the settings of each website. """
        for website in self.env['website'].sudo().search([('myndaris_calculator_retention', '>', 0)]):
            limit = fields.Datetime.now() - relativedelta(months=website.myndaris_calculator_retention)
            self.sudo().search([('website_id', '=', website.id), ('create_date', '<', limit)]).unlink()
