from odoo import fields, models


class DispatchDay(models.Model):
    _name = 'myndaris.dispatch.day'
    _description = "Dispatch Weekday"
    _order = 'weekday'
    _rec_name = 'weekday'

    timetable_id = fields.Many2one(
        comodel_name='myndaris.dispatch.timetable', required=True, ondelete='cascade', index=True)
    weekday = fields.Selection(
        selection=[
            ('0', "Monday"),
            ('1', "Tuesday"),
            ('2', "Wednesday"),
            ('3', "Thursday"),
            ('4', "Friday"),
            ('5', "Saturday"),
            ('6', "Sunday"),
        ],
        string="Day of the Week",
        required=True,
    )
    dispatch = fields.Boolean(string="Orders Leave")
    cutoff = fields.Float(
        string="Cut-off Time",
        default=14.0,
        help="The last time at which an order can be placed to leave on the same day.")
    delivery = fields.Boolean(string="Orders Arrive", help="The carriers deliver on this day.")

    _sql_constraints = [
        ('weekday_uniq', 'UNIQUE(timetable_id, weekday)',
         "Each day of the week can only be once in a timetable."),
        ('cutoff_range', 'CHECK(cutoff > 0 AND cutoff <= 24)',
         "The cut-off time must be between 0:01 and 24:00."),
    ]
