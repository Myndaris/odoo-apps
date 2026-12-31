from odoo import _, api, fields, models
from odoo.exceptions import UserError


class StoreImport(models.TransientModel):
    _name = 'myndaris.store.import'
    _description = "Create Stores from Contacts"

    partner_ids = fields.Many2many('res.partner', string="Contacts", default=lambda self: self._default_partners())
    service_ids = fields.Many2many('myndaris.store.service', string="Services")
    website_id = fields.Many2one('website', string="Website")
    publish = fields.Boolean(string="Publish them now")
    known_count = fields.Integer(compute='_compute_counts')
    without_position_count = fields.Integer(compute='_compute_counts')

    @api.model
    def _default_partners(self):
        if self.env.context.get('active_model') == 'res.partner':
            return self.env['res.partner'].browse(self.env.context.get('active_ids'))
        return False

    @api.depends('partner_ids')
    def _compute_counts(self):
        for wizard in self:
            partners = wizard._get_new_partners()
            wizard.known_count = len(wizard.partner_ids) - len(partners)
            wizard.without_position_count = len(partners.filtered(
                lambda partner: not self.env['myndaris.store']._get_partner_position(partner)))

    def _get_new_partners(self):
        """ Return the contacts that are not a store yet, also counting the archived stores. """
        self.ensure_one()
        partners = self.partner_ids._origin
        stores = self.env['myndaris.store'].with_context(active_test=False).search([
            ('partner_id', 'in', partners.ids),
        ])
        return partners - stores.partner_id

    def action_import(self):
        self.ensure_one()
        partners = self._get_new_partners()
        if not partners:
            raise UserError(_("Choose at least one contact that is not a store yet."))
        Store = self.env['myndaris.store']
        stores = Store.create([{
            **Store._prepare_vals_from_partner(partner),
            'partner_id': partner.id,
            'image_1920': partner.image_1920,
            'service_ids': [(6, 0, self.service_ids.ids)],
            'website_id': self.website_id.id,
            'is_published': self.publish,
        } for partner in partners])
        action = self.env['ir.actions.act_window']._for_xml_id('myndaris_store_locator.store_action')
        title = _("New Stores")
        return {
            **action,
            'name': title,
            'display_name': title,
            'domain': [('id', 'in', stores.ids)],
            'context': {},
        }
