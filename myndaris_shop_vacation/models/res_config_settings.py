from odoo import api, fields, models
from odoo.exceptions import ValidationError

from odoo.addons.base.models.res_partner import _tz_get


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    myndaris_vacation_enabled = fields.Boolean(
        related='website_id.myndaris_vacation_enabled', readonly=False)
    myndaris_vacation_mode = fields.Selection(
        related='website_id.myndaris_vacation_mode', readonly=False)
    myndaris_vacation_start = fields.Date(
        related='website_id.myndaris_vacation_start', readonly=False)
    myndaris_vacation_end = fields.Date(
        related='website_id.myndaris_vacation_end', readonly=False)
    myndaris_vacation_ship_date = fields.Date(
        related='website_id.myndaris_vacation_ship_date', readonly=False)
    myndaris_vacation_text = fields.Text(
        related='website_id.myndaris_vacation_text', readonly=False)
    myndaris_vacation_order_text = fields.Char(
        related='website_id.myndaris_vacation_order_text', readonly=False)
    myndaris_vacation_tz = fields.Selection(
        selection=_tz_get,
        string="Company Time Zone",
        compute='_compute_myndaris_vacation_tz',
        inverse='_inverse_myndaris_vacation_tz',
        help="The holiday starts and ends at midnight in this time zone."
             " It is saved in the contact of the company.",
    )

    @api.depends('website_id')
    def _compute_myndaris_vacation_tz(self):
        for settings in self:
            settings.myndaris_vacation_tz = settings.website_id.company_id.sudo().partner_id.tz

    def _inverse_myndaris_vacation_tz(self):
        for settings in self:
            company = settings.website_id.company_id
            timezone = settings.myndaris_vacation_tz
            if company and timezone != company.sudo().partner_id.tz:
                # sudo: administrators who can change the company may not be allowed to edit
                # contacts, and the time zone is saved in the one of the company.
                company.check_access('write')
                company.sudo().partner_id.tz = timezone

    # The check is here and not in the website because the settings write there one field at a time.
    @api.constrains(
        'myndaris_vacation_enabled',
        'myndaris_vacation_mode',
        'myndaris_vacation_start',
        'myndaris_vacation_end',
        'myndaris_vacation_ship_date',
    )
    def _check_myndaris_vacation_dates(self):
        for settings in self.filtered('myndaris_vacation_enabled'):
            first_day = settings.myndaris_vacation_start
            last_day = settings.myndaris_vacation_end
            if not first_day or not last_day:
                raise ValidationError(self.env._(
                    "Choose the first and the last day of the shop holiday."
                ))
            if last_day < first_day:
                raise ValidationError(self.env._(
                    "The last day of the shop holiday cannot be before the first one."
                ))
            ship_date = settings.myndaris_vacation_ship_date
            if (
                settings.myndaris_vacation_mode == 'delayed'
                and ship_date
                and ship_date <= last_day
            ):
                raise ValidationError(self.env._(
                    "Orders can only ship after the last day of the shop holiday."
                ))

    @api.onchange('myndaris_vacation_enabled')
    def _onchange_myndaris_vacation_enabled(self):
        if self.myndaris_vacation_enabled and not self.myndaris_vacation_tz:
            self.myndaris_vacation_tz = self.env.user.tz or self.env.context.get('tz')
