from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    myndaris_rest_active = fields.Boolean(related='company_id.myndaris_rest_active', readonly=False)
    myndaris_rest_max = fields.Integer(related='company_id.myndaris_rest_max', readonly=False)
    myndaris_rest_days = fields.Integer(related='company_id.myndaris_rest_days', readonly=False)
    myndaris_rest_later = fields.Boolean(related='company_id.myndaris_rest_later', readonly=False)
    myndaris_rest_all_companies = fields.Boolean(related='company_id.myndaris_rest_all_companies', readonly=False)
