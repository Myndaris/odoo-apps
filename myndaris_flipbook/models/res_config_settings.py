from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .flipbook import DEFAULT_MAX_SIZE


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    myndaris_flipbook_credit = fields.Boolean(related='website_id.myndaris_flipbook_credit', readonly=False)
    myndaris_flipbook_max_file_size = fields.Integer(
        string="Maximum PDF Size of the Flipbooks (MB)", default=DEFAULT_MAX_SIZE,
        config_parameter='myndaris_flipbook.max_file_size')

    @api.constrains('myndaris_flipbook_max_file_size')
    def _check_myndaris_flipbook_max_file_size(self):
        if any(settings.myndaris_flipbook_max_file_size < 1 for settings in self):
            raise ValidationError(self.env._("The maximum PDF size of the flipbooks must be at least 1 MB."))
