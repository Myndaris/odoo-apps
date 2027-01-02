from datetime import date, datetime

from odoo import fields
from odoo.exceptions import ValidationError
from odoo.fields import Command
from odoo.tests import tagged
from odoo.tools import mute_logger

from odoo.addons.myndaris_dispatch_timer.tests.common import DispatchCommon


@tagged('post_install', '-at_install')
class TestDispatchTimetable(DispatchCommon):
    # January 4, 2027 is a Monday.

    def test_before_and_after_cutoff(self):
        estimate = self._get_estimate('2027-01-04 13:59')
        self.assertEqual(estimate['situation'], 'before')
        self.assertEqual(estimate['dispatch'], date(2027, 1, 4))
        self.assertEqual(estimate['cutoff'], datetime(2027, 1, 4, 13, 0), "14:00 in Madrid")
        estimate = self._get_estimate('2027-01-04 14:00')
        self.assertEqual(estimate['situation'], 'after', "The cut-off itself is already late")
        self.assertEqual(estimate['dispatch'], date(2027, 1, 5))

    def test_each_weekday_has_its_own_cutoff(self):
        self.timetable.day_ids.filtered(lambda day: day.weekday == '4').cutoff = 11.5
        self.assertEqual(self._get_dates('2027-01-08 11:29')[0], '2027-01-08')
        self.assertEqual(self._get_dates('2027-01-08 11:30')[0], '2027-01-11')

    def test_weekend(self):
        self.assertEqual(
            self._get_dates('2027-01-08 18:00'), ('2027-01-11', '2027-01-12', '2027-01-13'))
        estimate = self._get_estimate('2027-01-09 10:00')
        self.assertEqual(estimate['situation'], 'closed')
        self.assertEqual(estimate['dispatch'], date(2027, 1, 11))

    def test_several_holidays_in_a_row(self):
        self._add_holiday('2027-01-05')
        self._add_holiday('2027-01-06', '2027-01-07')
        self._add_holiday('2027-01-08', stops_delivery=False)
        estimate = self._get_estimate('2027-01-06 10:00')
        self.assertEqual(estimate['situation'], 'holiday')
        self.assertEqual(estimate['dispatch'], date(2027, 1, 11))
        # It leaves on Monday 4. The carriers work on Friday 8, although the business is closed.
        self.assertEqual(
            self._get_dates('2027-01-04 10:00'), ('2027-01-04', '2027-01-08', '2027-01-11'))

    def test_yearly_holiday_over_the_end_of_the_year(self):
        self._add_holiday('2024-12-24', '2025-01-02', yearly=True)
        self.assertEqual(self._get_dates('2026-12-23 15:00')[0], '2027-01-04')
        self.assertEqual(self._get_dates('2027-01-01 10:00')[0], '2027-01-04')
        self.assertEqual(self._get_dates('2027-12-23 10:00')[0], '2027-12-23')

    def test_yearly_holiday_on_february_29(self):
        self._add_holiday('2024-02-29', yearly=True)
        self.assertEqual(self._get_dates('2028-02-29 10:00')[0], '2028-03-01')
        self.assertEqual(self._get_dates('2027-03-01 10:00')[0], '2027-03-01')

    def test_month_end(self):
        self.assertEqual(
            self._get_dates('2027-04-30 15:00'), ('2027-05-03', '2027-05-04', '2027-05-05'))

    def test_daylight_saving_time(self):
        """Clocks change in Madrid on March 28 and October 31, 2027, two Sundays."""
        self.timetable.day_ids.dispatch = True
        for day, hours in (('2027-03-27', 24), ('2027-03-28', 13), ('2027-10-31', 15)):
            with self.subTest(day=day):
                estimate = self._get_estimate(f'{day} 00:00' if hours != 24 else f'{day} 14:00')
                seconds = (estimate['cutoff'] - estimate['now']).total_seconds()
                # From 14:00 on the 27th to 14:00 on the 28th there are only 23 hours.
                self.assertEqual(seconds / 3600, 23 if hours == 24 else hours)

    def test_cutoff_at_the_end_of_the_day(self):
        self.timetable.day_ids.cutoff = 24
        self.assertEqual(self._get_dates('2027-01-04 23:59')[0], '2027-01-04')

    def test_the_message_expires_at_midnight(self):
        estimate = self._get_estimate('2027-01-04 20:00')
        self.assertEqual(estimate['expiry'], datetime(2027, 1, 4, 23, 0))
        estimate = self._get_estimate('2027-01-04 10:00')
        self.assertEqual(estimate['expiry'], estimate['cutoff'])

    def test_preparation_days(self):
        self._add_holiday('2027-01-06')
        estimate = self._get_estimate('2027-01-04 10:00', preparation=3)
        self.assertEqual(estimate['situation'], 'preparation')
        self.assertEqual(estimate['dispatch'], date(2027, 1, 8))
        self.assertEqual(
            self._get_estimate('2027-01-04 15:00', preparation=3)['dispatch'], date(2027, 1, 11))

    def test_transit_without_days(self):
        self.timetable.write({'transit_min': 0, 'transit_max': 0})
        self.assertEqual(
            self._get_dates('2027-01-04 10:00'), ('2027-01-04', '2027-01-04', '2027-01-04'))

    def test_delivery_on_saturday(self):
        self.timetable.day_ids.filtered(lambda day: day.weekday == '5').delivery = True
        self.assertEqual(
            self._get_dates('2027-01-08 10:00'), ('2027-01-08', '2027-01-09', '2027-01-11'))

    def test_destinations(self):
        balearic = self.env['res.country.state'].search(
            [('country_id', '=', self.spain.id), ('code', '=', 'PM')], limit=1)
        group = self.env['res.country.group'].create({
            'name': "Neighbours", 'country_ids': [Command.link(self.portugal.id)]})
        self.timetable.zone_ids = [
            Command.create({
                'name': "Islands", 'state_ids': [Command.set(balearic.ids)],
                'transit_min': 4, 'transit_max': 5}),
            Command.create({
                'name': "Neighbours", 'country_group_ids': [Command.set(group.ids)],
                'transit_min': 2, 'transit_max': 3}),
        ]
        get_days = self.timetable._get_transit_days
        nowhere = self.env['res.country.state']
        self.assertEqual(get_days(self.spain, balearic), (4, 5))
        self.assertEqual(get_days(self.spain, nowhere), (1, 2))
        self.assertEqual(get_days(self.portugal, nowhere), (2, 3))
        self.assertEqual(get_days(self.env['res.country'], nowhere), (1, 2))

    def test_country_without_transit_days(self):
        """The days of the own country are not promised to the other side of the world."""
        japan = self.env.ref('base.jp')
        estimate = self._get_estimate('2027-01-04 10:00', country=japan)
        self.assertEqual(estimate['dispatch'], date(2027, 1, 4))
        self.assertIsNone(estimate['arrival_from'])
        text = self._get_text({'kind': 'ship', 'days': 0}, '2027-01-04 10:00', country=japan)
        self.assertIn("it ships today", text)
        self.assertNotIn("arrival", text)
        self.company.country_id = False
        self.assertEqual(self._get_dates('2027-01-04 10:00', country=japan)[1], '2027-01-05')

    def test_group_with_the_own_country(self):
        self.company.country_id = self.spain
        group = self.env['res.country.group'].create({
            'name': "Europe", 'country_ids': [Command.set((self.spain | self.portugal).ids)]})
        self.timetable.zone_ids = [Command.create({
            'name': "Rest of Europe", 'country_group_ids': [Command.set(group.ids)],
            'transit_min': 4, 'transit_max': 6})]
        nowhere = self.env['res.country.state']
        self.assertEqual(self.timetable._get_transit_days(self.portugal, nowhere), (4, 6))
        self.assertEqual(self.timetable._get_transit_days(self.spain, nowhere), (1, 2))
        self.timetable.zone_ids.country_ids = self.spain
        self.assertEqual(self.timetable._get_transit_days(self.spain, nowhere), (4, 6))

    def test_business_that_never_ships(self):
        self.timetable.published = False
        self.timetable.day_ids.dispatch = False
        self.assertEqual(self._get_estimate('2027-01-04 10:00'), {})
        self.assertEqual(
            self.timetable._render_status({'kind': 'ship', 'days': 0}), '')
        with self.assertRaises(ValidationError):
            self.timetable.published = True

    def test_import_holidays(self):
        calendar = self.company.resource_calendar_id
        Leaves = self.env['resource.calendar.leaves']
        Leaves.search([('resource_id', '=', False)]).unlink()
        values = {'calendar_id': calendar.id, 'company_id': self.company.id}
        year = fields.Date.today().year + 1
        Leaves.create([
            {**values, 'name': "Summer closing", 'date_from': datetime(year, 8, 1, 22, 0),
             'date_to': datetime(year, 8, 4, 22, 0)},
            {**values, 'name': "Short afternoon", 'date_from': datetime(year, 9, 1, 13, 0),
             'date_to': datetime(year, 9, 1, 16, 0)},
            {**values, 'name': "Last year", 'date_from': datetime(year - 2, 9, 1),
             'date_to': datetime(year - 2, 9, 2)},
        ])
        for _attempt in range(2):
            self.timetable.action_import_holidays()
            self.assertEqual(self.timetable.holiday_ids.mapped('name'), ["Summer closing"])
        self.assertEqual(self.timetable.holiday_ids.date_from, date(year, 8, 2), "Time of Madrid")
        self.assertEqual(self.timetable.holiday_ids.date_to, date(year, 8, 4))

    def test_import_holidays_from_another_time_zone(self):
        """A holiday that was written in Madrid is also one day in the time of another warehouse."""
        Leaves = self.env['resource.calendar.leaves']
        Leaves.search([('resource_id', '=', False)]).unlink()
        year = fields.Date.today().year + 1
        Leaves.create({
            'name': "Epiphany",
            'company_id': self.company.id,
            'calendar_id': self.company.resource_calendar_id.id,
            'date_from': datetime(year, 1, 5, 23, 0),
            'date_to': datetime(year, 1, 6, 22, 59, 59),
        })
        for tz in ('Europe/Madrid', 'Atlantic/Canary', 'UTC', 'Europe/Athens'):
            with self.subTest(tz=tz):
                self.timetable.holiday_ids.unlink()
                self.timetable.tz = tz
                self.timetable.action_import_holidays()
                self.assertEqual(self.timetable.holiday_ids.date_from, date(year, 1, 6))
                self.assertEqual(self.timetable.holiday_ids.date_to, date(year, 1, 6))

    def test_wrong_values(self):
        with self.assertRaises(ValidationError):
            self._add_holiday('2027-01-05', '2027-01-04')
        with self.assertRaises(ValidationError):
            self.timetable.zone_ids = [Command.create({'name': "Nowhere"})]
        with self.assertRaises(ValidationError):
            self.env['myndaris.dispatch.timetable'].create(
                {'company_id': self.company.id, 'website_id': self.website.id})
        with mute_logger('odoo.sql_db'), self.assertRaises(Exception):
            self.timetable.write({'transit_min': 3, 'transit_max': 1})
            self.timetable.flush_recordset()

    def test_timetable_of_each_website(self):
        other_website = self.env['website'].create({'name': "Other", 'company_id': self.company.id})
        get_timetable = self.env['myndaris.dispatch.timetable']._get_for_website
        self.assertFalse(get_timetable(other_website))
        common = self.env['myndaris.dispatch.timetable'].create(
            {'company_id': self.company.id, 'published': True})
        self.assertEqual(get_timetable(other_website), common)
        self.assertEqual(get_timetable(self.website), self.timetable)
        # The website has its own timetable, and it is turned off.
        self.timetable.published = False
        self.assertFalse(self.website._myndaris_dt_get_timetable())

    def test_duplicate(self):
        self._add_holiday('2027-01-05')
        self.timetable.published = False
        copy = self.timetable.copy()
        self.assertEqual(len(copy.day_ids), 7)
        self.assertEqual(len(copy.holiday_ids), 1)
        self.assertFalse(copy.published)

    def test_time_zone_of_a_new_timetable(self):
        """When the module is installed, only the administrator can have a time zone."""
        self.env.user.tz = False
        self.company.partner_id.tz = False
        self.env.ref('base.user_admin').tz = 'Europe/Lisbon'
        timetables = self.env['myndaris.dispatch.timetable'].with_context(tz=False)
        self.assertEqual(timetables._default_tz(), 'Europe/Lisbon')
        self.company.partner_id.tz = 'Asia/Tokyo'
        self.assertEqual(timetables._default_tz(), 'Asia/Tokyo')
