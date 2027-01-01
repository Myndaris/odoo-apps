from odoo import api, fields, models
from odoo.exceptions import ValidationError

from ..tools import DEFAULT_EXTENSIONS, DEFAULT_MAX_SIZE, parse_extensions


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    myndaris_downloads_design = fields.Selection(related='website_id.myndaris_downloads_design', readonly=False)
    myndaris_downloads_consent = fields.Text(related='website_id.myndaris_downloads_consent', readonly=False)
    myndaris_downloads_privacy_url = fields.Char(related='website_id.myndaris_downloads_privacy_url', readonly=False)
    myndaris_downloads_retention_months = fields.Integer(
        related='website_id.myndaris_downloads_retention_months', readonly=False)
    myndaris_downloads_create_lead = fields.Boolean(
        related='website_id.myndaris_downloads_create_lead', readonly=False)
    myndaris_downloads_credit = fields.Boolean(related='website_id.myndaris_downloads_credit', readonly=False)
    myndaris_downloads_allowed_extensions = fields.Char(
        string="Types of File Allowed in the Downloads", default=DEFAULT_EXTENSIONS,
        config_parameter='myndaris_downloads.allowed_extensions')
    myndaris_downloads_max_file_size = fields.Integer(
        string="Biggest File of the Downloads (MB)", default=DEFAULT_MAX_SIZE,
        config_parameter='myndaris_downloads.max_file_size')
    myndaris_downloads_has_crm = fields.Boolean(
        compute='_compute_myndaris_downloads_has_crm', default=lambda self: 'crm.lead' in self.env)

    def _compute_myndaris_downloads_has_crm(self):
        self.myndaris_downloads_has_crm = 'crm.lead' in self.env

    @api.constrains('myndaris_downloads_allowed_extensions', 'myndaris_downloads_max_file_size')
    def _check_myndaris_downloads_files(self):
        for settings in self:
            if settings.myndaris_downloads_max_file_size < 1:
                raise ValidationError(self.env._("The biggest file of the downloads must be at least 1 MB."))

    def set_values(self):
        for settings in self:
            settings.myndaris_downloads_allowed_extensions = ', '.join(dict.fromkeys(
                parse_extensions(settings.myndaris_downloads_allowed_extensions))) or DEFAULT_EXTENSIONS
        return super().set_values()
