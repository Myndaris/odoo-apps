from datetime import datetime

from freezegun import freeze_time

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged

from .common import BusinessHoursMixin


@tagged('-at_install', 'post_install')
class TestBusinessHours(BusinessHoursMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['resource.calendar.leaves'].search([('resource_id', '=', False)]).unlink()
        cls.website = cls.env.ref('base.default_website').with_context(lang='en_US')
        cls.calendar = cls._create_calendar(cls.website.company_id)
        cls.website.write({
            'business_hours_calendar_id': cls.calendar.id,
            'business_hours_notice_enabled': True,
            'business_hours_notice_days': 7,
        })

    def _get_values(self, now, website=None):
        """ `now` is in UTC. The spaces of the times depend on the version of Babel. """
        with freeze_time(now):
            return (website or self.website)._get_business_hours_values()

    def _clean(self, text):
        return text.replace('\u202f', ' ').replace('\xa0', ' ')

    def _get_row(self, values, name):
        row, = [row for row in values['week'] if row['name'] == name]
        return row

    def test_status(self):
        # 4 March 2026 is a Wednesday.
        for now, is_open, detail in (
            ("2026-03-04 07:59:59", False, "Opens today at 9:00 AM"),
            ("2026-03-04 08:00:00", True, "Closes at 2:00 PM"),
            ("2026-03-04 13:00:00", False, "Opens today at 5:00 PM"),
            ("2026-03-04 19:00:00", False, "Opens tomorrow at 9:00 AM"),
            ("2026-03-06 19:00:00", False, "Opens on Monday at 9:00 AM"),
        ):
            with self.subTest(now=now):
                status = self._get_values(now)['status']
                self.assertEqual(status['is_open'], is_open)
                self.assertEqual(self._clean(status['detail']), detail)

    def test_next_change(self):
        self.assertEqual(self._get_values("2026-03-04 12:59:00")['refresh'], 61)
        # The highlighted day changes at midnight in Madrid.
        self.assertEqual(self._get_values("2026-03-04 22:59:00")['refresh'], 61)

    def test_change_of_the_clocks(self):
        """ On 29 March 2026 the clocks of Madrid go from 2:00 to 3:00, on 25 October from 3:00 to 2:00. """
        self.website.business_hours_calendar_id = self._create_calendar(
            self.website.company_id, hours=[(9, 14)], weekdays=range(7))
        # At 1:00 in Madrid there are 7 hours left in March and 9 in October.
        self.assertEqual(self._get_values("2026-03-29 00:00:00")['refresh'], 7 * 3600 + 1)
        self.assertEqual(self._get_values("2026-10-24 23:00:00")['refresh'], 9 * 3600 + 1)

    def test_week(self):
        values = self._get_values("2026-03-04 10:00:00")
        self.assertEqual(
            [row['name'] for row in values['week']],
            ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"])
        self.assertEqual([row['name'] for row in values['week'] if row['is_today']], ["Wednesday"])
        self.assertEqual(
            [self._clean(text) for text in self._get_row(values, "Monday")['intervals']],
            ["9:00 AM – 2:00 PM", "5:00 PM – 8:00 PM"])
        self.assertFalse(self._get_row(values, "Sunday")['intervals'])
        self.assertFalse(values['show_week_title'])

    def test_hours_after_midnight(self):
        # Fridays from 20:00 to 2:00, written in Odoo as two days.
        calendar = self._create_calendar(self.website.company_id, hours=[(20, 24)], weekdays=[4])
        calendar.attendance_ids = [(0, 0, {
            'dayofweek': '5', 'hour_from': 0, 'hour_to': 2})]
        self.website.business_hours_calendar_id = calendar
        # Saturday at 1:00 in Madrid.
        values = self._get_values("2026-03-07 00:00:00")
        self.assertTrue(values['status']['is_open'])
        self.assertEqual(self._clean(values['status']['detail']), "Closes at 2:00 AM")
        self.assertEqual(
            [self._clean(text) for text in self._get_row(values, "Friday")['intervals']], ["8:00 PM – 2:00 AM"])
        self.assertFalse(self._get_row(values, "Saturday")['intervals'])

    def test_open_all_day(self):
        self.website.business_hours_calendar_id = self._create_calendar(
            self.website.company_id, hours=[(0, 24)], weekdays=range(7))
        values = self._get_values("2026-03-04 10:00:00")
        self.assertEqual(values['status']['detail'], '')
        self.assertEqual(self._get_row(values, "Monday")['intervals'], ["Open 24 hours"])

    def test_one_day_off(self):
        self._create_closing(self.calendar, "2026-03-04 23:00:00", "2026-03-05 22:59:59", text="Local holiday")
        values = self._get_values("2026-03-04 20:00:00")
        self.assertEqual(self._clean(values['status']['detail']), "Opens on Friday at 9:00 AM")
        row = self._get_row(values, "Thursday")
        self.assertFalse(row['intervals'])
        self.assertEqual(row['note'], "March 5 · Local holiday")
        closing, = values['closings']
        self.assertEqual(closing['dates'], "Closed on Thursday, March 5")
        self.assertEqual(self._clean(closing['reopening']), "We open again on Friday, March 6 at 9:00 AM")
        self.assertNotIn("Private reason", str(values))

    def test_part_of_a_day(self):
        self._create_closing(self.calendar, "2026-12-24 13:00:00", "2026-12-24 22:59:59", text=False)
        values = self._get_values("2026-12-21 10:00:00")
        closing, = values['closings']
        self.assertEqual(self._clean(closing['dates']), "Closed on Thursday, December 24 from 5:00 PM")
        row = self._get_row(values, "Thursday")
        self.assertEqual([self._clean(text) for text in row['intervals']], ["9:00 AM – 2:00 PM"])
        self.assertEqual(row['note'], "December 24")

    def test_texts_do_not_change_during_the_closing(self):
        self._create_closing(self.calendar, "2026-12-24 13:00:00", "2026-12-29 22:59:59")
        for now in ("2026-12-21 10:00:00", "2026-12-28 10:00:00"):
            with self.subTest(now=now):
                closing, = self._get_values(now)['closings']
                self.assertEqual(
                    self._clean(closing['dates']), "Closed from December 24 at 5:00 PM to December 29")

    def test_long_holidays(self):
        self._create_closing(self.calendar, "2026-07-31 22:00:00", "2026-08-16 21:59:59")
        values = self._get_values("2026-08-05 10:00:00")
        self.assertEqual(self._clean(values['status']['detail']), "Opens on Monday, August 17 at 9:00 AM")
        self.assertEqual(values['closings'][0]['dates'], "Closed from August 1 to August 16")
        # The table shows the hours that customers will find after the holidays.
        self.assertTrue(values['show_week_title'])
        self.assertEqual(len(self._get_row(values, "Monday")['intervals']), 2)

    def test_other_days_off(self):
        company = self.env['res.company'].create({'name': "Other company"})
        leaves = self.env['resource.calendar.leaves']
        resource = self.env['resource.resource'].create({'name': "Employee", 'calendar_id': self.calendar.id})
        dates = {'date_from': "2026-03-04 23:00:00", 'date_to': "2026-03-05 22:59:59"}
        leaves.create({**dates, 'resource_id': resource.id, 'calendar_id': self.calendar.id})
        # Saved now: Odoo works out the company of the pending records all together, with only one company.
        leaves.with_company(company).create({**dates, 'calendar_id': False}).flush_recordset()
        other_schedule = leaves.create({**dates, 'calendar_id': self._create_calendar(self.website.company_id).id})
        self.assertFalse(self._get_values("2026-03-04 10:00:00")['closings'])
        # A public holiday of the whole company. The Time Off app does not allow overlapping ones.
        other_schedule.unlink()
        leaves.with_company(self.website.company_id).create({**dates, 'calendar_id': False})
        self.assertEqual(len(self._get_values("2026-03-04 10:00:00")['closings']), 1)

    def test_default_and_unusable_schedules(self):
        now = "2026-03-04 10:00:00"
        company = self.website.company_id
        self.website.business_hours_calendar_id = False
        company.resource_calendar_id = self.calendar
        self.assertTrue(self._get_values(now)['configured'])
        # Schedules without opening times, such as those created by Odoo with eight hours a day: the
        # hours that Odoo places around noon are not opening hours.
        calendars = self.env['resource.calendar'].create([
            {'name': "Undefined", 'company_id': company.id, 'calendar_type': 'undefined'},
            {'name': "Eight hours a day", 'company_id': company.id, 'attendance_ids': [
                (5, 0, 0),
                (0, 0, {'dayofweek': '0', 'hour_from': 9, 'hour_to': 14}),
                (0, 0, {'dayofweek': '1', 'hour_from': 0, 'hour_to': 0, 'duration_hours': 8}),
            ]},
        ])
        empty = self._create_calendar(company)
        empty.attendance_ids.unlink()
        for calendar in calendars | empty:
            with self.subTest(calendar=calendar.name):
                self.website.business_hours_calendar_id = calendar
                self.assertFalse(self._get_values(now)['configured'])

    def test_schedule_with_dates(self):
        """ Variable schedules have dates and repetitions, not days of the week. """
        self.website.business_hours_calendar_id = self.env['resource.calendar'].create({
            'name': "Winter market",
            'company_id': self.website.company_id.id,
            'calendar_type': 'variable',
            'global_leave_ids': [(5, 0, 0)],
            'attendance_ids': [
                (0, 0, {'date': "2026-03-05", 'hour_from': 10, 'hour_to': 13}),
                (0, 0, {
                    'date': "2026-02-21", 'hour_from': 9, 'hour_to': 14,
                    'recurrency': True, 'recurrency_type': 'weeks', 'recurrency_interval': 2,
                }),
            ],
        })
        values = self._get_values("2026-03-04 10:00:00")
        self.assertEqual(self._clean(values['status']['detail']), "Opens tomorrow at 10:00 AM")
        self.assertEqual(
            [row['name'] for row in values['week'] if row['intervals']], ["Thursday", "Saturday"])
        # The next Saturday of the market is 21 March.
        values = self._get_values("2026-03-10 10:00:00")
        self.assertEqual(self._clean(values['status']['detail']), "Opens on Saturday, March 21 at 9:00 AM")

    def test_deleted_schedule(self):
        """ The website goes back to the working hours of the company. """
        self.website.company_id.resource_calendar_id = self._create_calendar(
            self.website.company_id, hours=[(8, 15)])
        self.assertEqual(self.website.business_hours_calendar_id, self.calendar)
        self.calendar.unlink()
        self.assertFalse(self.website.business_hours_calendar_id)
        values = self._get_values("2026-03-04 10:00:00")
        self.assertEqual(self._clean(values['status']['detail']), "Closes at 3:00 PM")

    def test_visitors(self):
        """ Visitors have no access to the schedules, but they see the hours. """
        self._create_closing(self.calendar, "2026-03-04 23:00:00", "2026-03-05 22:59:59")
        public = self.website.with_user(self.website.user_id)
        values = self._get_values("2026-03-04 10:00:00", website=public)
        self.assertTrue(values['status']['is_open'])
        self.assertFalse(values['can_edit'])
        self.assertEqual(len(values['closings']), 1)

    def test_notices(self):
        self._create_closing(self.calendar, "2026-07-31 22:00:00", "2026-08-16 21:59:59", text="Summer")
        self._create_closing(self.calendar, "2026-08-18 22:00:00", "2026-08-19 21:59:59", notice=False)

        def get_notices(now):
            with freeze_time(now):
                return self.website._get_business_closing_notices()

        self.assertFalse(get_notices("2026-07-20 10:00:00"))
        # One day before, the notice is sent hidden.
        notices = get_notices("2026-07-24 12:00:00")
        self.assertTrue(notices['hidden'])
        self.assertEqual(
            notices['items'][0]['from'], datetime.fromisoformat("2026-07-24T22:00:00+00:00").timestamp())
        notices = get_notices("2026-07-25 10:00:00")
        self.assertFalse(notices['hidden'])
        item, = notices['items']
        self.assertEqual(item['text'], "Summer")
        self.assertEqual(item['dates'], "Closed from August 1 to August 16")
        self.assertEqual(self._clean(item['reopening']), "We open again on Monday, August 17 at 9:00 AM")
        self.assertTrue(get_notices("2026-08-10 10:00:00"))
        self.assertFalse(get_notices("2026-08-16 22:00:00"))
        self.website.business_hours_notice_enabled = False
        self.assertFalse(get_notices("2026-08-10 10:00:00"))

    def test_notice_two_months_before(self):
        """ With the maximum of days, the notice sent one day before also tells when the business opens again. """
        self.website.business_hours_notice_days = 60
        self._create_closing(self.calendar, "2026-05-03 22:00:00", "2026-05-05 21:59:59")
        with freeze_time("2026-03-04 10:00:00"):
            notices = self.website._get_business_closing_notices()
        self.assertTrue(notices['hidden'])
        item, = notices['items']
        self.assertEqual(item['dates'], "Closed from May 4 to May 5")
        self.assertEqual(self._clean(item['reopening']), "We open again on Wednesday, May 6 at 9:00 AM")
        # The block only lists the closing dates of the next 60 days.
        self.assertFalse(self._get_values("2026-03-04 10:00:00")['closings'])

    def test_days_of_notice(self):
        for days in (-1, 61):
            with self.subTest(days=days), self.assertRaises(ValidationError):
                self.website.business_hours_notice_days = days

    def test_new_closing_dates(self):
        """ Closing dates created from the website start with the whole day in the zone of the company. """
        leaves = self.env['resource.calendar.leaves'].with_context(
            business_hours_closing=True, host_id=self.website.id,
            allowed_company_ids=self.website.company_id.ids)
        with freeze_time("2026-08-05 22:30:00"):
            defaults = leaves.default_get(['date_from', 'date_to', 'calendar_id'])
        self.assertEqual(defaults['date_from'], datetime(2026, 8, 5, 22, 0))
        self.assertEqual(defaults['date_to'], datetime(2026, 8, 6, 21, 59, 59))
        self.assertEqual(defaults['calendar_id'], self.calendar.id)

    def test_new_closing_dates_of_another_website(self):
        """ The button of the settings opens the closing dates of the website being configured. """
        calendar = self._create_calendar(self.website.company_id)
        website = self.env['website'].create({
            'name': "Second website",
            'company_id': self.website.company_id.id,
            'business_hours_calendar_id': calendar.id,
        })
        leaves = self.env['resource.calendar.leaves'].with_context(
            business_hours_closing=True, host_id=self.website.id,
            allowed_company_ids=self.website.company_id.ids)
        self.assertEqual(leaves.default_get(['calendar_id'])['calendar_id'], self.calendar.id)
        leaves = leaves.with_context(business_hours_website_id=website.id)
        self.assertEqual(leaves.default_get(['calendar_id'])['calendar_id'], calendar.id)

    def test_schedule_with_absences(self):
        """ The lines of a schedule that are absences are not opening hours, nor changes of a day. """
        attendances = self.env['resource.calendar.attendance']
        if 'work_entry_type_id' not in attendances._fields:
            self.skipTest("The work entries app is not installed")
        absence = self.env['hr.work.entry.type'].create({
            'name': "Not at work", 'code': "MYNDARIS_ABSENCE", 'count_as': 'absence'})
        self.calendar.attendance_ids.filtered(
            lambda line: line.dayofweek == '0' and line.hour_from == 17).work_entry_type_id = absence
        row = self._get_row(self._get_values("2026-03-04 10:00:00"), "Monday")
        self.assertEqual([self._clean(text) for text in row['intervals']], ["9:00 AM – 2:00 PM"])
        self.assertFalse(row['note'])

    def test_new_closing_dates_of_another_company(self):
        """ The closing dates of a website must not close the websites of the company being used. """
        company = self.website.company_id
        other_company = self.env['res.company'].create({'name': "Other company"})
        calendar = self._create_calendar(other_company)
        website = self.env['website'].create({
            'name': "Website of the other company",
            'company_id': other_company.id,
            'business_hours_calendar_id': calendar.id,
        })
        fields_list = ['calendar_id', 'company_id', 'date_from', 'date_to']

        def get_defaults(companies, **context):
            return self.env['resource.calendar.leaves'].with_context(
                business_hours_closing=True, allowed_company_ids=companies.ids, **context,
            ).default_get(fields_list)

        # From the settings of the website, with its company not selected.
        with self.assertRaisesRegex(UserError, "Other company"):
            get_defaults(company, business_hours_website_id=website.id)
        # With both companies selected, the form shows the company of the website.
        for companies in (other_company, company + other_company):
            defaults = get_defaults(companies, business_hours_website_id=website.id)
            self.assertEqual(defaults['calendar_id'], calendar.id)
            self.assertEqual(defaults['company_id'], other_company.id)
        # From the menu nobody has chosen a website: the one of the company being used is taken.
        defaults = get_defaults(other_company, host_id=self.website.id)
        self.assertEqual(defaults['calendar_id'], calendar.id)
        self.assertEqual(defaults['company_id'], other_company.id)
        # Schedules without a company only close the websites that use them.
        calendar.company_id = False
        defaults = get_defaults(company, business_hours_website_id=website.id)
        self.assertEqual(defaults['calendar_id'], calendar.id)

    def test_new_closing_dates_without_schedule(self):
        """ They are for the whole company, so it must be the one of the website. """
        company = self.website.company_id
        other_company = self.env['res.company'].create({'name': "Other company"})
        website = self.env['website'].create({'name': "Second website", 'company_id': other_company.id})
        other_company.resource_calendar_id = False
        leaves = self.env['resource.calendar.leaves'].with_context(
            business_hours_closing=True, business_hours_website_id=website.id)
        with self.assertRaises(UserError):
            leaves.with_context(allowed_company_ids=company.ids).default_get(['calendar_id'])
        defaults = leaves.with_context(allowed_company_ids=other_company.ids).default_get(['calendar_id'])
        self.assertFalse(defaults.get('calendar_id'))

    def test_copied_closing_dates(self):
        closing = self._create_closing(self.calendar, "2026-12-24 13:00:00", "2026-12-24 22:59:59")
        values = closing._copy_leave_vals()
        self.assertEqual(values['business_hours_text'], "Holidays")
        self.assertTrue(values['business_hours_notice'])

    def test_employees_cannot_publish(self):
        """ Employees write their own days off, but they cannot turn them into closing dates. """
        user = new_test_user(
            self.env, login='business_hours_employee', groups='base.group_user',
            company_id=self.website.company_id.id)
        resource = self.env['resource.resource'].create({
            'name': "Employee",
            'user_id': user.id,
            'company_id': self.website.company_id.id,
            'calendar_id': self.calendar.id,
        })
        leave = self.env['resource.calendar.leaves'].with_user(user).create({
            'resource_id': resource.id,
            'calendar_id': self.calendar.id,
            'date_from': "2026-03-04 23:00:00",
            'date_to': "2026-03-05 22:59:59",
            'business_hours_text': "Closed forever",
            'business_hours_notice': True,
        })
        leave.write({'name': "Doctor"})
        with self.assertRaises(AccessError):
            leave.write({'resource_id': False})
        self.assertFalse(self._get_values("2026-03-04 10:00:00")['closings'])
        # Whoever manages the closing dates can do it.
        leave.sudo().write({'resource_id': False})
        self.assertEqual(len(self._get_values("2026-03-04 10:00:00")['closings']), 1)
