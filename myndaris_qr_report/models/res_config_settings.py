from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    myndaris_qr_emergency = fields.Boolean(related='company_id.myndaris_qr_emergency', readonly=False)
    myndaris_qr_emergency_text = fields.Char(
        related='company_id.myndaris_qr_emergency_text', readonly=False)
    myndaris_qr_emergency_default = fields.Char(related='company_id.myndaris_qr_emergency_default')
    myndaris_qr_contact = fields.Boolean(related='company_id.myndaris_qr_contact', readonly=False)
    myndaris_qr_privacy_url = fields.Char(related='company_id.myndaris_qr_privacy_url', readonly=False)
    myndaris_qr_retention_days = fields.Integer(
        related='company_id.myndaris_qr_retention_days', readonly=False)
    myndaris_qr_network_day = fields.Integer(related='company_id.myndaris_qr_network_day', readonly=False)
    myndaris_qr_credit = fields.Boolean(related='company_id.myndaris_qr_credit', readonly=False)
