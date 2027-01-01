from odoo import api, fields, models

from .document_logo import get_layout


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    myndaris_logo_size = fields.Selection(related='company_id.myndaris_logo_size', readonly=False, required=True)
    myndaris_logo_height = fields.Integer(related='company_id.myndaris_logo_height', readonly=False)
    myndaris_logo_width = fields.Integer(related='company_id.myndaris_logo_width', readonly=False)
    myndaris_logo_side = fields.Selection(related='company_id.myndaris_logo_side', readonly=False, required=True)
    myndaris_logo_has_sides = fields.Boolean(compute='_compute_myndaris_logo_has_sides')

    @api.depends('company_id.external_report_layout_id')
    def _compute_myndaris_logo_has_sides(self):
        for settings in self:
            layout = get_layout(settings.company_id)
            settings.myndaris_logo_has_sides = bool(layout and layout.has_sides)
