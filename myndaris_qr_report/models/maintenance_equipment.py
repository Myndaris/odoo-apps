from odoo import api, fields, models


class MaintenanceEquipment(models.Model):
    _inherit = 'maintenance.equipment'

    myndaris_qr_point_ids = fields.One2many(
        comodel_name='myndaris.qr.point', inverse_name='equipment_id', string="QR Report Points", copy=False)
    myndaris_qr_point_count = fields.Integer(string="QR Codes", compute='_compute_myndaris_qr_point_count')

    @api.depends('myndaris_qr_point_ids')
    def _compute_myndaris_qr_point_count(self):
        for equipment in self:
            equipment.myndaris_qr_point_count = len(equipment.myndaris_qr_point_ids)

    def action_myndaris_qr_points(self):
        """Open the QR codes of the equipment or, if there is none, offer to create it."""
        self.ensure_one()
        points = self.myndaris_qr_point_ids
        if not points:
            action = self.env['ir.actions.act_window']._for_xml_id('myndaris_qr_report.action_create_points')
            action['context'] = {'default_source': 'equipment', 'default_equipment_ids': self.ids}
            return action
        action = self.env['ir.actions.act_window']._for_xml_id('myndaris_qr_report.action_report_point')
        action['domain'] = [('equipment_id', '=', self.id)]
        action['context'] = {'default_equipment_id': self.id}
        if len(points) == 1:
            action.update(res_id=points.id, views=[(False, 'form')])
        return action
