from odoo import api, fields, models
from odoo.exceptions import ValidationError

from ..tools import Closing


class DispatchHoliday(models.Model):
    _name = 'myndaris.dispatch.holiday'
    _description = "Dispatch Holiday"
    _order = 'date_from, id'

    timetable_id = fields.Many2one(
        comodel_name='myndaris.dispatch.timetable', required=True, ondelete='cascade', index=True)
    name = fields.Char(string="Holiday", required=True, translate=True, copy=True)
    date_from = fields.Date(string="First Day", required=True)
    date_to = fields.Date(
        string="Last Day",
        compute='_compute_date_to',
        store=True,
        readonly=False,
        required=True,
        precompute=True,
    )
    yearly = fields.Boolean(string="Every Year", help="Repeat it every year on the same dates.")
    stops_delivery = fields.Boolean(
        string="No Deliveries",
        default=True,
        help="The carriers do not deliver on these days either. Turn it off if only your business closes.")

    @api.depends('date_from')
    def _compute_date_to(self):
        for holiday in self:
            if holiday.date_from and (not holiday.date_to or holiday.date_to < holiday.date_from):
                holiday.date_to = holiday.date_from

    @api.constrains('date_from', 'date_to', 'yearly')
    def _check_dates(self):
        for holiday in self:
            if holiday.date_to < holiday.date_from:
                raise ValidationError(self.env._(
                    "The last day of the holiday \"%s\" is before the first one.", holiday.name))
            if holiday.yearly and (holiday.date_to - holiday.date_from).days > 360:
                raise ValidationError(self.env._(
                    "The holiday \"%s\" is too long to be repeated every year.", holiday.name))

    def _get_closings(self):
        return [
            Closing(
                holiday.name, holiday.date_from, holiday.date_to, holiday.yearly, holiday.stops_delivery)
            for holiday in self
            if holiday.date_from and holiday.date_to
        ]
