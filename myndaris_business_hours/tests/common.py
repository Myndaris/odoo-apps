class BusinessHoursMixin:
    """ A shop in Madrid (UTC+1 in winter, UTC+2 in summer), closed on Saturdays and Sundays. """

    @classmethod
    def _create_calendar(cls, company, hours=((9, 14), (17, 20)), weekdays=range(5)):
        # The hours of a schedule are in the time zone of the company.
        company.tz = 'Europe/Madrid'
        return cls.env['resource.calendar'].create({
            'name': "Shop hours",
            'company_id': company.id,
            'global_leave_ids': [(5, 0, 0)],
            'attendance_ids': [(5, 0, 0)] + [
                (0, 0, {
                    'dayofweek': str(weekday),
                    'hour_from': start,
                    'hour_to': end,
                })
                for weekday in weekdays for start, end in hours
            ],
        })

    @classmethod
    def _create_closing(cls, calendar, date_from, date_to, text="Holidays", notice=True):
        """ The dates are in UTC, as in the database. """
        return cls.env['resource.calendar.leaves'].create({
            'name': "Private reason",
            'calendar_id': calendar.id,
            'date_from': date_from,
            'date_to': date_to,
            'business_hours_text': text,
            'business_hours_notice': notice,
        })
