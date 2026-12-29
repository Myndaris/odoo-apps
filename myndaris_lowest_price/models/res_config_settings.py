from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    myndaris_lowest_price_enabled = fields.Boolean(
        related='website_id.myndaris_lowest_price_enabled', readonly=False)
    myndaris_lowest_price_in_shop = fields.Boolean(
        related='website_id.myndaris_lowest_price_in_shop', readonly=False)
    myndaris_lowest_price_days = fields.Integer(
        related='website_id.myndaris_lowest_price_days', readonly=False)
    myndaris_lowest_price_text = fields.Char(
        related='website_id.myndaris_lowest_price_text', readonly=False)
    myndaris_lowest_price_progressive = fields.Boolean(
        related='website_id.myndaris_lowest_price_progressive', readonly=False)
    myndaris_price_history_start = fields.Datetime(
        related='website_id.myndaris_price_history_start')
