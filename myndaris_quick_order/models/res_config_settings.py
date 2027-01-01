from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    myndaris_quick_order_access = fields.Selection(related='website_id.myndaris_quick_order_access', readonly=False)
    myndaris_quick_order_tag_ids = fields.Many2many(related='website_id.myndaris_quick_order_tag_ids', readonly=False)
    myndaris_quick_order_category_ids = fields.Many2many(
        related='website_id.myndaris_quick_order_category_ids', readonly=False)
    myndaris_quick_order_menu = fields.Boolean(related='website_id.myndaris_quick_order_menu', readonly=False)
    myndaris_quick_order_cart_link = fields.Boolean(
        related='website_id.myndaris_quick_order_cart_link', readonly=False)
    myndaris_quick_order_max_lines = fields.Integer(
        related='website_id.myndaris_quick_order_max_lines', readonly=False)
    myndaris_quick_order_list_months = fields.Integer(
        related='website_id.myndaris_quick_order_list_months', readonly=False)
    myndaris_quick_order_credit = fields.Boolean(related='website_id.myndaris_quick_order_credit', readonly=False)
