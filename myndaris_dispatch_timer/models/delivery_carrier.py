from datetime import timedelta

from odoo import fields, models
from odoo.tools.date_utils import localized

# The same margin as `_get_estimate_delivery_days`, for the days on which there is no work.
MARGIN_DAYS = 30


class DeliveryCarrier(models.Model):
    _inherit = 'delivery.carrier'

    def _myndaris_dt_get_delivery_days(self, now):
        """Return the dates that the checkout offers for this delivery method.

        :param datetime now: the moment of the order. `_get_estimate_delivery_days` only knows the
            dates of this moment, and the preview needs the ones of another day.
        :return: a sorted list of dates, which is empty if the method has no estimated dates
        """
        self.ensure_one()
        if not self.enable_delivery_estimate:
            return []
        if fields.Date.to_date(now) == fields.Date.today():
            return [fields.Date.to_date(day) for day in self._get_estimate_delivery_days()]
        first = self.delivery_estimate_lead_days
        last = first + self.delivery_estimate_range_days
        start = localized(now)
        intervals = self.delivery_calendar_id._work_intervals_batch(
            start, start + timedelta(days=last + MARGIN_DAYS))[False]
        return sorted({interval[0].date() for interval in intervals})[first:last + 1]
