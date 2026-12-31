from datetime import time

from babel.dates import get_day_names

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import format_time
from odoo.tools.misc import babel_locale_parse, get_lang

DAYS = [
    ('0', "Monday"),
    ('1', "Tuesday"),
    ('2', "Wednesday"),
    ('3', "Thursday"),
    ('4', "Friday"),
    ('5', "Saturday"),
    ('6', "Sunday"),
]


class StoreOpening(models.Model):
    _name = 'myndaris.store.opening'
    _description = "Store Opening Hours"
    _order = 'day_from, hour_from, id'

    store_id = fields.Many2one('myndaris.store', required=True, index=True, ondelete='cascade')
    day_from = fields.Selection(DAYS, string="From", required=True, default='0')
    day_to = fields.Selection(DAYS, string="To", required=True, default='4')
    hour_from = fields.Float(string="Opens", required=True, default=10)
    hour_to = fields.Float(string="Closes", required=True, default=20)

    @api.constrains('hour_from', 'hour_to')
    def _check_hours(self):
        for opening in self:
            if not (0 <= opening.hour_from < 24 and 0 <= opening.hour_to <= 24):
                raise ValidationError(_("The opening hours must be between 00:00 and 24:00."))
            if opening.hour_from == opening.hour_to:
                raise ValidationError(_(
                    "The opening and closing time cannot be the same. For a store that never closes, "
                    "write from 00:00 to 24:00."))

    def _is_all_day(self):
        self.ensure_one()
        return self.hour_from == 0 and self.hour_to == 24

    @api.model
    def _to_time(self, hour):
        minutes = round(hour * 60) % (24 * 60)
        return time(minutes // 60, minutes % 60)

    def _get_days_label(self):
        """ Return the days in the language of the visitor, for example "Monday – Friday". """
        self.ensure_one()
        names = get_day_names('wide', 'stand-alone', babel_locale_parse(get_lang(self.env).code))
        names = [names[int(day)] for day in dict.fromkeys((self.day_from, self.day_to))]
        return " – ".join(name[:1].upper() + name[1:] for name in names)

    def _get_hours_label(self):
        self.ensure_one()
        if self._is_all_day():
            return _("Open 24 hours")
        return " – ".join(
            format_time(self.env, self._to_time(hour), time_format='short')
            for hour in (self.hour_from, self.hour_to))

    def _get_structured_data(self):
        """ Return the line as an OpeningHoursSpecification of schema.org. """
        self.ensure_one()
        first, last = int(self.day_from), int(self.day_to)
        days = range(first, last + 1 if last >= first else last + 8)
        # A store that closes at midnight or never: "00:00" as closing time would mean a closed day.
        closes = '23:59' if self.hour_to in (0, 24) else self._to_time(self.hour_to).strftime('%H:%M')
        return {
            '@type': 'OpeningHoursSpecification',
            'dayOfWeek': [DAYS[day % 7][1] for day in days],
            'opens': self._to_time(self.hour_from).strftime('%H:%M'),
            'closes': closes,
        }
