from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from babel.dates import format_skeleton, format_time

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools.misc import babel_locale_parse, format_date, get_lang

from ..tools import DAY, MINUTE, group_by_day, merge_intervals, round_up

# Closing dates are announced this number of days before, at most.
CLOSING_DAYS = 60
MAX_CLOSINGS = 6
MAX_NOTICES = 3
# Schedules are read a bit further than the last closing date, to know when the business opens again.
REOPENING_DAYS = 14
MAX_DAYS = 400


class Website(models.Model):
    _inherit = 'website'

    business_hours_calendar_id = fields.Many2one(
        'resource.calendar', string="Opening Hours Schedule", ondelete='set null')
    business_hours_notice_enabled = fields.Boolean(string="Closing Notice", default=True)
    business_hours_notice_days = fields.Integer(string="Days of Notice", default=7)

    @api.constrains('business_hours_notice_days')
    def _check_business_hours_notice_days(self):
        for website in self:
            if not 0 <= website.business_hours_notice_days <= CLOSING_DAYS:
                raise ValidationError(self.env._(
                    "The days of notice must be between 0 and %s.", CLOSING_DAYS))

    # ------------------------------------------------------------
    # Reading the working schedule
    # ------------------------------------------------------------

    def _get_business_hours_calendar(self):
        """ Return the working schedule with the opening hours, in sudo mode. """
        self.ensure_one()
        # sudo: visitors cannot read working schedules. Only opening times, closing dates and the
        # texts written for the website are shown to them.
        website = self.sudo()
        return website.business_hours_calendar_id or website.company_id.resource_calendar_id

    def _get_business_hours_tz(self):
        """ Working schedules have no time zone: their hours are those of the company of the website. """
        self.ensure_one()
        # sudo: visitors cannot read every company. Only its time zone is used.
        return ZoneInfo(self.sudo().company_id._get_company_tz())

    def _get_business_hours_leaves_domain(self):
        """ Days off without a schedule belong to a whole company: keep only those of the website. """
        return [
            ('count_as', '=', 'absence'),
            '|', ('calendar_id', '!=', False), ('company_id', '=', self.sudo().company_id.id),
        ]

    def _search_business_closings(self, calendar, start, end, domain=()):
        """ Return the closing dates between two aware datetimes, in sudo mode. """
        return calendar.env['resource.calendar.leaves'].search([
            *domain,
            *self._get_business_hours_leaves_domain(),
            ('resource_id', '=', False),
            ('calendar_id', 'in', [False, calendar.id]),
            ('date_to', '>', start.astimezone(UTC).replace(tzinfo=None)),
            ('date_from', '<=', end.astimezone(UTC).replace(tzinfo=None)),
        ], order='date_from, id')

    def _get_business_hours_schedule(self, days=CLOSING_DAYS):
        """ Read the opening hours around today and around the current and next closing dates.

        :param days: number of days, from now, in which the closing dates are looked for
        :return: False without a working schedule, or a dict with the time zone of the business
            (`tz`), its date (`today`), the current time in UTC (`now`), the closing dates
            (`closings`), the opening intervals without them (`usual`) and the real ones (`real`).
            The intervals are in the time zone of the business.
        """
        calendar = self._get_business_hours_calendar()
        if not calendar:
            return False
        tz = self._get_business_hours_tz()
        # In UTC, because Python compares and subtracts two times of the same zone as they are read
        # on the clock, without the hour that is gained or lost when the clocks change.
        now = fields.Datetime.now().replace(tzinfo=UTC)
        # Yesterday is needed for the hours that end after midnight.
        start, end = now - DAY, now + timedelta(days=days)
        closings = self._search_business_closings(calendar, now, end)
        if closings:
            first = min(closings.mapped('date_from')).replace(tzinfo=UTC)
            last = max(closings.mapped('date_to')).replace(tzinfo=UTC) + timedelta(days=REOPENING_DAYS)
            start = max(min(start, first), now - timedelta(days=MAX_DAYS))
            end = min(max(end, last), now + timedelta(days=MAX_DAYS))
        start, end = (
            datetime.combine(day, time.min, tzinfo=tz)
            for day in (start.astimezone(tz).date(), end.astimezone(tz).date() + DAY))

        def get_intervals(leaves_domain):
            # Undefined schedules and lines with only a duration have a number of hours, but not
            # opening times: Odoo places the hours around noon.
            if calendar.calendar_type == 'undefined' or any(calendar.attendance_ids.mapped('duration_based')):
                return []
            # Always with `compute_leaves`: it is also what leaves out the lines of the schedule that
            # are absences in the work entries app, which are never opening hours.
            intervals = calendar._work_intervals_batch(start, end, domain=leaves_domain)
            return merge_intervals((begin, stop) for begin, stop, _records in intervals[False])

        return {
            'tz': tz,
            'today': now.astimezone(tz).date(),
            'now': now,
            'closings': closings,
            'usual': get_intervals([('id', '=', False)]),
            'real': get_intervals(self._get_business_hours_leaves_domain()),
        }

    # ------------------------------------------------------------
    # Dates and times in the language of the visitor
    # ------------------------------------------------------------

    def _format_business_time(self, moment):
        # Babel and not format_time() of Odoo, whose "short" format is not that of the language: 09:00 AM.
        locale = babel_locale_parse(get_lang(self.env).code)
        return format_time(moment.time(), format='short', locale=locale)

    def _format_business_weekday(self, day):
        return format_date(self.env, day, date_format='EEEE')

    def _format_business_date(self, day):
        """ Return the day and the month, for example "August 17". """
        locale = babel_locale_parse(get_lang(self.env).code)
        try:
            return format_skeleton('MMMMd', datetime.combine(day, time.min), locale=locale)
        except KeyError:
            return format_date(self.env, day, date_format='long')

    def _format_business_day(self, day):
        """ Return the day of the week, the day and the month, for example "Monday, August 17". """
        return self.env._(
            "%(weekday)s, %(date)s",
            weekday=self._format_business_weekday(day), date=self._format_business_date(day))

    # ------------------------------------------------------------
    # Content of the block and of the notices
    # ------------------------------------------------------------

    def _get_business_hours_status(self, schedule):
        """ Return if the business is open now, and when that changes. """
        _ = self.env._
        now = schedule['now']
        for start, end in schedule['real']:
            if end <= now:
                continue
            if start <= now:
                detail = ''
                if end - now < DAY:
                    detail = _("Closes at %(time)s", time=self._format_business_time(end))
                return {'is_open': True, 'label': _("Open now"), 'detail': detail}
            at = self._format_business_time(start)
            days = (start.date() - schedule['today']).days
            if days == 0:
                detail = _("Opens today at %(time)s", time=at)
            elif days == 1:
                detail = _("Opens tomorrow at %(time)s", time=at)
            elif days < 7:
                detail = _("Opens on %(day)s at %(time)s", day=self._format_business_weekday(start), time=at)
            else:
                detail = _("Opens on %(day)s at %(time)s", day=self._format_business_day(start.date()), time=at)
            return {'is_open': False, 'label': _("Closed now"), 'detail': detail}
        return {'is_open': False, 'label': _("Closed now"), 'detail': ''}

    def _format_business_interval(self, start, end):
        if end - start >= DAY:
            return self.env._("Open 24 hours")
        return f"{self._format_business_time(start)} – {self._format_business_time(end)}"

    def _get_business_hours_week(self, schedule):
        """ Return the hours of the next seven days, sorted as the weeks of the visitor's language. """
        today = schedule['today']
        usual, real = group_by_day(schedule['usual']), group_by_day(schedule['real'])
        days = [today + DAY * number for number in range(7)]
        # During long holidays, "closed" seven times is useless: show the hours after them.
        is_usual = not any(real.get(day) for day in days) and any(usual.get(day) for day in days)
        first_weekday = int(get_lang(self.env).week_start) - 1
        rows = []
        for day in sorted(days, key=lambda day: (day.weekday() - first_weekday) % 7):
            intervals = (usual if is_usual else real).get(day, [])
            note = ''
            if not is_usual and intervals != usual.get(day, []):
                texts = [self._format_business_date(day)]
                texts += [
                    closing['text'] for closing in schedule['descriptions']
                    if closing['text'] and closing['start'].date() <= day <= closing['last_day']
                ]
                note = ' · '.join(texts)
            weekday = self._format_business_weekday(day)
            rows.append({
                'name': weekday[:1].upper() + weekday[1:],
                # The usual hours are not those of today.
                'is_today': day == today and not is_usual,
                'intervals': [self._format_business_interval(*interval) for interval in intervals],
                'note': note,
            })
        return {'rows': rows, 'is_usual': is_usual}

    def _describe_business_closing(self, closing, schedule):
        """ Return the texts of a closing, with times only on days when the business also opens. """
        _ = self.env._
        start, end = (
            round_up(moment.replace(tzinfo=UTC).astimezone(schedule['tz']))
            for moment in (closing.date_from, closing.date_to))
        first = start.date()
        last = last_day = max(first, (end - MINUTE).date())
        lost = [
            (max(begin, start), min(stop, end))
            for begin, stop in schedule['usual'] if begin < end and stop > start
        ]
        real = group_by_day(schedule['real'])
        start_time = end_time = None
        if any(begin < start.replace(tzinfo=None) for begin, _stop in real.get(first, [])):
            if first == last or (lost and lost[0][0].date() == first):
                start_time = lost[0][0] if lost else start
            else:
                first += DAY
        if any(stop > end.replace(tzinfo=None) for _begin, stop in real.get(last, [])):
            if first == last or (lost and (lost[-1][1] - MINUTE).date() == last):
                end_time = lost[-1][1] if lost else end
            else:
                last -= DAY

        if first == last:
            day = self._format_business_day(first)
            if start_time and end_time:
                dates = _(
                    "Closed on %(day)s from %(start)s to %(end)s", day=day,
                    start=self._format_business_time(start_time), end=self._format_business_time(end_time))
            elif start_time:
                dates = _("Closed on %(day)s from %(time)s", day=day, time=self._format_business_time(start_time))
            elif end_time:
                dates = _("Closed on %(day)s until %(time)s", day=day, time=self._format_business_time(end_time))
            else:
                dates = _("Closed on %(day)s", day=day)
        else:
            points = [
                _("%(day)s at %(time)s", day=self._format_business_date(day), time=self._format_business_time(at))
                if at else self._format_business_date(day)
                for day, at in ((first, start_time), (last, end_time))
            ]
            dates = _("Closed from %(start)s to %(end)s", start=points[0], end=points[1])

        reopening = ''
        opening = next((begin for begin, _stop in schedule['real'] if begin >= end), None)
        if opening and not end_time and not (start_time and opening.date() == last):
            reopening = _(
                "We open again on %(day)s at %(time)s",
                day=self._format_business_day(opening.date()), time=self._format_business_time(opening))
        return {
            'text': closing.business_hours_text or '',
            'dates': dates,
            'reopening': reopening,
            'start': start,
            'last_day': last_day,
            'changes_hours': bool(lost),
        }

    def _get_business_hours_values(self):
        """ Return the values of the opening hours block. Every text is ready to be shown. """
        self.ensure_one()
        _ = self.env._
        values = {
            'configured': False,
            'can_edit': self.env.user.has_group('website.group_website_restricted_editor'),
            'hint': _("Only you can see this message: write the opening hours in a working schedule, "
                      "with the start and end time of each day, and choose it in Website > "
                      "Configuration > Settings > Opening Hours."),
        }
        schedule = self._get_business_hours_schedule()
        if not schedule or not schedule['usual']:
            return values
        now = schedule['now']
        schedule['descriptions'] = [
            self._describe_business_closing(closing, schedule) for closing in schedule['closings']]
        closings = [
            closing for closing in schedule['descriptions'] if closing['changes_hours']][:MAX_CLOSINGS]
        week = self._get_business_hours_week(schedule)
        midnight = datetime.combine(schedule['today'] + DAY, time.min, tzinfo=schedule['tz'])
        next_change = min([midnight.astimezone(UTC)] + [
            moment.astimezone(UTC) for interval in schedule['real'] for moment in interval if moment > now])
        values.update({
            'configured': True,
            'status': self._get_business_hours_status(schedule),
            'week': week['rows'],
            'week_title': _("Usual opening hours") if week['is_usual'] else _("Opening hours"),
            'show_week_title': week['is_usual'],
            'closed': _("Closed"),
            'today': _("Today"),
            'closings': closings,
            'closings_title': _("Closing dates"),
            'refresh': int((next_change - now).total_seconds()) + 1,
        })
        return values

    def _get_business_closing_notices(self):
        """ Return the notices of the top of the website, or False if there is nothing to announce. """
        self.ensure_one()
        if not self.business_hours_notice_enabled:
            return False
        calendar = self._get_business_hours_calendar()
        if not calendar:
            return False
        now = fields.Datetime.now().replace(tzinfo=UTC)
        notice = timedelta(days=self.business_hours_notice_days)
        # Notices that start tomorrow are sent hidden, for pages that stay open.
        closings = self._search_business_closings(
            calendar, now, now + notice + DAY, [('business_hours_notice', '=', True)])[:MAX_NOTICES]
        if not closings:
            return False
        # One more day, because of the notices that start tomorrow.
        schedule = self._get_business_hours_schedule(days=CLOSING_DAYS + 1)
        items = []
        for closing in closings:
            begin = (closing.date_from - notice).replace(tzinfo=UTC)
            end = closing.date_to.replace(tzinfo=UTC)
            description = self._describe_business_closing(closing, schedule)
            items.append({
                'text': description['text'],
                'dates': description['dates'],
                'reopening': description['reopening'],
                'from': round(begin.timestamp()),
                'until': round(end.timestamp()),
                'hidden': begin > now,
            })
        return {
            'items': items,
            'hidden': all(item['hidden'] for item in items),
            'title': self.env._("Closing notice"),
        }
