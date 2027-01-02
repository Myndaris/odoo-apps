"""Days of dispatch and delivery, without any access to the database."""
from collections import namedtuple
from datetime import timedelta
from itertools import islice

from dateutil.relativedelta import relativedelta

DAY = timedelta(days=1)
# If nothing is found in this time, the business does not ship.
MAX_DAYS = 400

Closing = namedtuple('Closing', ['name', 'start', 'end', 'yearly', 'stops_delivery'])


def is_closed_on(closing, day):
    if not closing.yearly:
        return closing.start <= day <= closing.end
    # A closing from December to January started the year before.
    years = day.year - closing.start.year
    return any(
        closing.start + relativedelta(years=shift) <= day <= closing.end + relativedelta(years=shift)
        for shift in (years, years - 1)
    )


class DispatchCalendar:
    """The days on which a business hands over its parcels, and on which its carriers deliver them.

    :param set dispatch_weekdays: numbers of the days of the week, Monday is 0
    :param set delivery_weekdays: numbers of the days of the week, Monday is 0
    :param list closings: `Closing` tuples
    """

    def __init__(self, dispatch_weekdays, delivery_weekdays, closings):
        self.dispatch_weekdays = dispatch_weekdays
        self.delivery_weekdays = delivery_weekdays
        self.closings = closings

    def get_closing(self, day):
        return next((closing for closing in self.closings if is_closed_on(closing, day)), None)

    def is_dispatch_day(self, day):
        return day.weekday() in self.dispatch_weekdays and not self.get_closing(day)

    def is_delivery_day(self, day):
        return day.weekday() in self.delivery_weekdays and not any(
            closing.stops_delivery and is_closed_on(closing, day) for closing in self.closings)

    def iter_dispatch_days(self, start):
        """Iterate over the dispatch days from `start`, which is included."""
        return (day for day in self._iter_days(start) if self.is_dispatch_day(day))

    def get_dispatch_day(self, first_day, preparation):
        """Return the day on which an order leaves, or None.

        :param date first_day: the dispatch day on which an order without preparation leaves
        :param int preparation: how many dispatch days later it leaves
        """
        return next(islice(self.iter_dispatch_days(first_day), preparation, None), None)

    def get_delivery_day(self, dispatch_day, transit):
        """Return the day on which a parcel arrives, or None.

        :param int transit: days in transit. With 0, it arrives on the day it leaves, if it is
            possible
        """
        start = dispatch_day + DAY if transit else dispatch_day
        days = (day for day in self._iter_days(start) if self.is_delivery_day(day))
        return next(islice(days, max(transit - 1, 0), None), None)

    @staticmethod
    def _iter_days(start):
        return (start + offset * DAY for offset in range(MAX_DAYS))
