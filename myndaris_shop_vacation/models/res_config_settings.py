from odoo import api, fields, models
from odoo.exceptions import ValidationError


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
        string="Company Time Zone",
        related='website_id.company_id.tz',
        readonly=False,
        help="The holiday starts and ends at midnight in this time zone."
             " It is saved in the company.",
    )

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
        # UTC is also what Odoo sets when it cannot guess the time zone of a new company.
        if self.myndaris_vacation_enabled and self.myndaris_vacation_tz in (False, 'UTC'):
            self.myndaris_vacation_tz = (
                self.env.user.tz or self.env.context.get('tz') or self.myndaris_vacation_tz)
