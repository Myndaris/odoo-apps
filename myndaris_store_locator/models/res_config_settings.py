from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    myndaris_stores_map = fields.Selection(related='website_id.myndaris_stores_map', readonly=False)
    myndaris_stores_tile_url = fields.Char(related='website_id.myndaris_stores_tile_url', readonly=False)
    myndaris_stores_tile_credit = fields.Char(related='website_id.myndaris_stores_tile_credit', readonly=False)
    myndaris_stores_tile_credit_url = fields.Char(
        related='website_id.myndaris_stores_tile_credit_url', readonly=False)
    myndaris_stores_tile_privacy_url = fields.Char(
        related='website_id.myndaris_stores_tile_privacy_url', readonly=False)
    myndaris_stores_directions = fields.Selection(
        related='website_id.myndaris_stores_directions', readonly=False)
    myndaris_stores_unit = fields.Selection(related='website_id.myndaris_stores_unit', readonly=False)
    myndaris_stores_credit = fields.Boolean(related='website_id.myndaris_stores_credit', readonly=False)
