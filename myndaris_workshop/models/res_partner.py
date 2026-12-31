from odoo import api, fields, models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    myndaris_vehicle_ids = fields.One2many(
        comodel_name='myndaris.workshop.vehicle', inverse_name='partner_id', string="Vehicles",
        groups='myndaris_workshop.group_workshop_user')
    myndaris_vehicle_count = fields.Integer(
        string="Vehicle Count", compute='_compute_myndaris_vehicle_count',
        groups='myndaris_workshop.group_workshop_user')

    @api.depends('myndaris_vehicle_ids')
    def _compute_myndaris_vehicle_count(self):
        for partner in self:
            partner.myndaris_vehicle_count = len(partner.myndaris_vehicle_ids)

    def action_view_myndaris_vehicles(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'myndaris_workshop.workshop_vehicle_action')
        action['domain'] = [('partner_id', '=', self.id)]
        action['context'] = {'default_partner_id': self.id}
        return action
