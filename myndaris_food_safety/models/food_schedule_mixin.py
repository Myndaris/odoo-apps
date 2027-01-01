from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models
from odoo.exceptions import ValidationError

MONTHS = {'monthly': 1, 'quarterly': 3, 'yearly': 12}


class FoodScheduleMixin(models.AbstractModel):
    """How often something has to be checked or cleaned."""
    _name = 'myndaris.food.schedule.mixin'
    _description = "Food Safety Schedule"

    frequency = fields.Selection([
        ('daily', "Every day"),
        ('weekly', "Every week"),
        ('monthly', "Every month"),
        ('quarterly', "Every 3 months"),
        ('yearly', "Every year"),
        ('manual', "Only when needed"),
    ], "Frequency", required=True, default='daily')
    times_per_day = fields.Integer("Times a day", default=1)
    weekday = fields.Selection([
        ('0', "Monday"), ('1', "Tuesday"), ('2', "Wednesday"), ('3', "Thursday"),
        ('4', "Friday"), ('5', "Saturday"), ('6', "Sunday"),
    ], "Day of the week", default='0')
    start_date = fields.Date(
        "Start date", required=True, default=fields.Date.context_today, copy=False,
        help="Nothing is pending before this date. The monthly, quarterly and yearly checks are counted "
             "from here the first time, and from the last time they were done afterwards.")
    frequency_text = fields.Char("When", compute='_compute_frequency_text')

    @api.constrains('frequency', 'times_per_day', 'weekday')
    def _check_schedule(self):
        for item in self:
            if item.frequency == 'daily' and not 1 <= item.times_per_day <= 12:
                raise ValidationError(self.env._("The number of times a day must be between 1 and 12."))
            if item.frequency == 'weekly' and not item.weekday:
                raise ValidationError(self.env._("Choose the day of the week."))

    @api.depends('frequency', 'times_per_day', 'weekday')
    @api.depends_context('lang')
    def _compute_frequency_text(self):
        frequencies = dict(self._fields['frequency']._description_selection(self.env))
        weekdays = dict(self._fields['weekday']._description_selection(self.env))
        for item in self:
            text = frequencies.get(item.frequency, '')
            if item.frequency == 'daily' and item.times_per_day > 1:
                text = self.env._("%s times a day", item.times_per_day)
            elif item.frequency == 'weekly' and item.weekday:
                text = self.env._("Every week, on %s", weekdays[item.weekday])
            item.frequency_text = text

    def _is_planned(self):
        self.ensure_one()
        return self.active

    def _get_pending(self, day, done_today, last_day):
        """What is left to do on a day in which the premises are open.

        :param day: the date
        :param done_today: how many times it has been done on that date
        :param last_day: date of the last time it was done, or None
        :return: (times left, date since it is pending)
        """
        self.ensure_one()
        if self.frequency == 'manual' or day < self.start_date:
            return 0, None
        if self.frequency == 'daily':
            return max(self.times_per_day - done_today, 0), day
        if self.frequency == 'weekly':
            since = day - timedelta(days=(day.weekday() - int(self.weekday)) % 7)
            pending = since >= self.start_date and (not last_day or last_day < since)
        else:
            since = self.start_date
            if last_day:
                since = last_day + relativedelta(months=MONTHS[self.frequency])
            pending = since <= day
        return (1, since) if pending else (0, None)
