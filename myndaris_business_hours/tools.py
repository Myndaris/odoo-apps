"""Opening hours as lists of (start, end), without any access to the database."""
from collections import defaultdict
from datetime import datetime, time, timedelta

DAY = timedelta(days=1)
MINUTE = timedelta(minutes=1)


def round_up(moment):
    """ Return the next whole minute. The end of a day (23:59, 23:59:59...) is the next midnight. """
    if moment.second or moment.microsecond:
        moment = moment.replace(second=0, microsecond=0) + MINUTE
    if (moment.hour, moment.minute) == (23, 59):
        moment += MINUTE
    return moment


def merge_intervals(intervals):
    """ Sort the intervals and join those that touch each other, such as 20:00-24:00 and 0:00-2:00. """
    result = []
    for start, end in sorted((round_up(start), round_up(end)) for start, end in intervals):
        if start >= end:
            continue
        if result and start <= result[-1][1]:
            result[-1] = (result[-1][0], max(result[-1][1], end))
        else:
            result.append((start, end))
    return result


def group_by_day(intervals):
    """ Return {date: [(start, end)]} with the times read on the clock of the business.

    Hours that end after midnight belong to the day they start. Intervals of 24 hours or more are
    cut at every midnight.
    """
    days = defaultdict(list)
    for start, end in intervals:
        start, end = start.replace(tzinfo=None), end.replace(tzinfo=None)
        if end - start < DAY:
            days[start.date()].append((start, end))
            continue
        while start < end:
            stop = min(end, datetime.combine(start.date() + DAY, time.min))
            days[start.date()].append((start, stop))
            start = stop
    return dict(days)
