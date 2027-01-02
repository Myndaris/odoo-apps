from odoo import _, api, fields, models
from odoo.exceptions import UserError


class BusinessCardCreate(models.TransientModel):
    _name = 'myndaris.business.card.create'
    _description = "Create Business Cards"

    source = fields.Selection(
        '_get_sources', string="Take Them From", required=True,
        default=lambda self: self._get_sources()[0][0])
    company_id = fields.Many2one(
        'res.company', string="Company", required=True, default=lambda self: self.env.company)
    partner_ids = fields.Many2many(
        'res.partner', string="People", compute='_compute_partner_ids', store=True, readonly=False,
        domain=[('is_company', '=', False)])
    is_published = fields.Boolean(
        string="Publish Them Now", help="Off: they are drafts, so that you can review them before anybody sees them.")
    existing_count = fields.Integer(compute='_compute_existing_count')

    @api.model
    def _get_sources(self):
        sources = [('users', _("Users of Odoo")), ('contacts', _("Contacts"))]
        if 'hr.employee.public' in self.env:
            sources.insert(0, ('employees', _("Employees")))
        return sources

    @api.model
    def default_get(self, fields_list):
        """ Start with the records selected in the list of contacts or users. """
        defaults = super().default_get(fields_list)
        model, ids = self.env.context.get('active_model'), self.env.context.get('active_ids')
        if ids and model in ('res.partner', 'res.users'):
            records = self.env[model].browse(ids)
            partners = records if model == 'res.partner' else records.partner_id
            defaults.update({
                'source': 'contacts' if model == 'res.partner' else 'users',
                'partner_ids': [fields.Command.set(partners.filtered(lambda partner: not partner.is_company).ids)],
            })
        return defaults

    @api.depends('source', 'company_id')
    def _compute_partner_ids(self):
        """ Propose everybody who has no card yet. """
        for wizard in self:
            if wizard.source == 'employees':
                employees = self.env['hr.employee.public'].search([('company_id', '=', wizard.company_id.id)])
                partners = employees.work_contact_id
            elif wizard.source == 'users':
                users = self.env['res.users'].search([
                    ('share', '=', False), ('company_ids', 'in', wizard.company_id.ids)])
                partners = users.partner_id
            else:
                partners = self.env['res.partner']
            wizard.partner_ids = partners - wizard._get_cards(partners).partner_id

    @api.depends('partner_ids', 'company_id')
    def _compute_existing_count(self):
        for wizard in self:
            wizard.existing_count = len(wizard._get_cards(wizard.partner_ids).partner_id)

    def _get_cards(self, partners):
        """ Return the cards that these people already have in the company. """
        self.ensure_one()
        return self.env['myndaris.business.card'].search([
            ('partner_id', 'in', partners.ids), ('company_id', '=', self.company_id.id)])

    def action_create(self):
        self.ensure_one()
        Card = self.env['myndaris.business.card']
        partners = self.partner_ids._origin.filtered('name')
        partners -= self._get_cards(partners).partner_id
        if not partners:
            raise UserError(_("Choose at least one person who does not have a business card yet."))
        vals_list, incomplete_partners = [], partners.browse()
        for partner in partners:
            values, is_incomplete = Card._get_person_values(partner, self.company_id)
            vals_list.append({
                # Without the empty values, so that the card takes those of the company.
                **{name: value for name, value in values.items() if value},
                'partner_id': partner.id,
                'company_id': self.company_id.id,
                'state': 'published' if self.is_published else 'draft',
            })
            if is_incomplete:
                incomplete_partners += partner
        cards = Card.create(vals_list)
        action = self.env['ir.actions.act_window']._for_xml_id('myndaris_business_card.business_card_action')
        if len(cards) == 1:
            action.update({'res_id': cards.id, 'views': [(False, 'form')], 'view_mode': 'form'})
        else:
            action['domain'] = [('id', 'in', cards.ids)]
            action['display_name'] = _("New Business Cards")
        incomplete = cards.filtered(lambda card: card.partner_id in incomplete_partners)
        return incomplete._get_incomplete_notice(action) if incomplete else action
