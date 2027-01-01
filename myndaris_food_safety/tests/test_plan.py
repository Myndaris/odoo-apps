from datetime import date, datetime, timedelta

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import Form, tagged

from odoo.addons.myndaris_food_safety import uninstall_hook

from .common import FoodSafetyCommon


@tagged('post_install', '-at_install')
class TestFoodPlan(FoodSafetyCommon):

    def test_first_plan_is_ready(self):
        site = self.env.ref('myndaris_food_safety.site_main')
        self.assertGreaterEqual(len(site.equipment_ids), 5)
        self.assertGreaterEqual(len(site.task_ids), 12)
        self.assertEqual(len(self.env['myndaris.food.allergen'].search([('code', '!=', False)])), 14)

    def test_schedule(self):
        monday = date(2026, 6, 1)
        task = self.task
        self.assertEqual(task._get_pending(monday, 0, None), (1, monday))
        self.assertEqual(task._get_pending(monday, 1, monday), (0, monday))
        task.write({'frequency': 'weekly', 'weekday': '0'})
        wednesday = monday + timedelta(days=2)
        self.assertEqual(task._get_pending(wednesday, 0, monday - timedelta(days=1)), (1, monday))
        self.assertEqual(task._get_pending(wednesday, 0, monday), (0, None))
        task.write({'frequency': 'monthly'})
        self.assertEqual(task._get_pending(monday, 0, date(2026, 5, 2)), (0, None))
        self.assertEqual(task._get_pending(monday, 0, date(2026, 4, 20)), (1, date(2026, 5, 20)))
        task.frequency = 'manual'
        self.assertEqual(task._get_pending(monday, 0, None), (0, None))
        task.write({'frequency': 'weekly', 'start_date': wednesday})
        self.assertEqual(task._get_pending(wednesday, 0, None)[0], 0, "Nothing is late before the start date")
        with self.assertRaises(ValidationError):
            self.fridge.times_per_day = 0

    def test_day_uses_time_zone_of_premises(self):
        self.site.tz = 'Pacific/Auckland'
        start, end = self.site._get_utc_bounds(date(2026, 6, 10), date(2026, 6, 10))
        self.assertEqual((start, end), (datetime(2026, 6, 9, 12), datetime(2026, 6, 10, 12)))
        # The day of a change of time has 25 hours
        self.site.tz = 'Europe/Madrid'
        start, end = self.site._get_utc_bounds(date(2026, 10, 25), date(2026, 10, 25))
        self.assertEqual(end - start, timedelta(hours=25))

    def test_day_that_ends_after_midnight(self):
        """A closing clean at 00:30 belongs to the night that has just ended."""
        monday, tuesday = date(2026, 6, 1), date(2026, 6, 2)
        # 00:30 on Tuesday in Madrid
        cleaning = self.env['myndaris.food.cleaning'].with_user(self.cook).create({
            'task_id': self.task.id, 'date': '2026-06-01 22:30:00'})
        pending = lambda day: self.site._get_day_plan(day)['pending_tasks']
        self.assertEqual((cleaning.day, pending(monday), pending(tuesday)), (tuesday, 1, 0))
        self.site.day_end = 5
        self.assertEqual((cleaning.day, pending(monday), pending(tuesday)), (monday, 0, 1))
        self.assertEqual(self.site._get_utc_bounds(monday, monday), (datetime(2026, 6, 1, 3), datetime(2026, 6, 2, 3)))
        self.assertEqual(self.site._get_working_day(datetime(2026, 6, 2, 2, 59)), monday)
        self.assertEqual(self.site._get_working_day(datetime(2026, 6, 2, 3)), tuesday)
        with self.assertRaises(ValidationError):
            self.site.day_end = 13

    def test_reminder_time(self):
        self.site.write({'day_end': 5, 'reminder_time': 1})
        self.assertEqual(self.site._get_reminder_delay(), 20)
        for vals in ({'reminder_time': 4.5}, {'reminder_time': 24}, {'reminder_time': 23.5, 'day_end': 0}):
            with self.assertRaises(ValidationError, msg=str(vals)), self.cr.savepoint():
                self.site.write(vals)
        self.site.write({'reminder': False, 'reminder_time': 4.5})

    def test_closed_dates(self):
        today = self.site._get_working_day()
        self.assertTrue(self.site._get_day_plan()['pending'])
        closure = self.env['myndaris.food.closure'].create({'site_id': self.site.id, 'date_from': today})
        self.assertEqual(closure.date_to, today)
        self.assertEqual(self.site._get_day_plan()['pending'], 0)
        self.assertFalse(self.env['myndaris.food.site'].with_user(self.cook).get_board(self.site.id)['is_open'])
        self.assertTrue(self.site._is_open(today + timedelta(days=1)))
        with self.assertRaises(ValidationError):
            closure.date_to = today - timedelta(days=1)

    def test_suggested_limits(self):
        with Form(self.env['myndaris.food.equipment']) as form:
            form.name = "New one"
            for equipment_type, unit, limits in (
                ('fridge', 'f', ('between', 32, 39)), ('fridge', 'c', ('between', 0, 4)),
                ('freezer', 'c', ('max', 0, -18)), ('freezer', 'f', ('max', 0, 0)),
                ('hot', 'f', ('min', 145, 0)), ('hot', 'c', ('min', 63, 0)), ('display', 'c', ('between', 0, 4)),
                ('oil', 'polar', ('max', 0, 25)), ('oil', 'c', (False, 0, 0)), ('other', 'c', (False, 0, 0)),
            ):
                with self.subTest(equipment_type=equipment_type, unit=unit):
                    form.equipment_type = equipment_type
                    if form.unit != unit:
                        form.unit = unit
                    self.assertEqual((form.limit_type, form.limit_min, form.limit_max), limits)
            form.equipment_type = 'oil'
            self.assertEqual(form.unit, 'polar', "The oil is measured in polar compounds")
            form.equipment_type = 'freezer'
            self.assertEqual((form.unit, form.limit_max), ('c', -18))

    def test_area_with_records_stays_in_its_premises(self):
        other = self.env['myndaris.food.site'].create({'name': "Second", 'responsible_id': self.manager.id})
        self.area.site_id = other
        self.area.site_id = self.site
        self.env['myndaris.food.cleaning'].create({'task_id': self.task.id})
        self.task.active = False
        with self.assertRaises(UserError):
            self.area.site_id = other

    def test_pending_and_void(self):
        self.assertEqual(self.site.pending_count, 3)
        reading = self._read(3)
        self.site.invalidate_recordset(['pending_count'])
        self.assertEqual(self.site.pending_count, 2)
        reading.write({'is_void': True, 'correction_reason': "It was the other fridge"})
        self.site.invalidate_recordset(['pending_count'])
        self.assertEqual(self.site.pending_count, 3, "A record made by mistake does not count")
        today = self.site._get_working_day()
        self.site[('mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun')[today.weekday()]] = False
        self.assertEqual(self.site._get_day_plan()['pending'], 0, "Nothing is pending on a closed day")

    def test_board(self):
        Site = self.env['myndaris.food.site'].with_user(self.cook)
        board = Site.get_board(self.site.id)
        self.assertEqual((board['pending'], board['total']), (3, 3))
        self.assertFalse(board['is_manager'])
        board = Site.board_save_reading(self.fridge.id, 3.4, self.staff.id)
        self.assertEqual(board['pending'], 2)
        self.assertEqual(board['equipment'][0]['last_value'], 3.4)
        self.assertIn("Alex Romero", board['equipment'][0]['last_by'])
        with self.assertRaises(ValidationError), self.cr.savepoint():
            Site.board_save_reading(self.fridge.id, 14)
        board = Site.board_save_reading(self.fridge.id, 14, False, "Called the technician")
        self.assertEqual(len(board['incidents']), 1)
        board = Site.board_save_cleaning([self.task.id], self.staff.id)
        self.assertEqual((board['pending'], board['total']), (0, 3))
        self.assertTrue(Site.get_board(0)['site_id'])

    def test_reminder(self):
        reminder = self.env.ref('myndaris_food_safety.mail_activity_type_reminder')
        Site = self.env['myndaris.food.site']
        self.site.reminder_time = 0
        mails = self.env['mail.mail'].search_count([])
        Site._cron_send_reminders()
        activity = self.site.activity_ids.filtered(lambda a: a.activity_type_id == reminder)
        self.assertEqual(activity.user_id, self.manager)
        self.assertIn("2 temperatures and 1 cleaning tasks", activity.summary)
        self.assertEqual(self.env['mail.mail'].search_count([]), mails, "The reminder sends no email")
        Site._cron_send_reminders()
        self.assertEqual(len(self.site.activity_ids), 1, "Only one reminder a day")
        cook_site = Site.with_user(self.cook)
        cook_site.board_save_reading(self.fridge.id, 3)
        cook_site.board_save_reading(self.fridge.id, 3)
        self.assertTrue(self.site.activity_ids)
        cook_site.board_save_cleaning([self.task.id])
        self.site.invalidate_recordset()
        self.assertFalse(self.site.activity_ids, "The reminder disappears when everything is done")

    def test_uninstall_removes_records_and_activities(self):
        self.site.reminder_time = 0
        self.env['myndaris.food.site']._cron_send_reminders()
        self._read(9, corrective_action="Moved the food")
        uninstall_hook(self.env)
        for model in ('reading', 'incident', 'correction'):
            self.assertFalse(self.env[f'myndaris.food.{model}'].search_count([]))
        self.assertFalse(self.env['mail.activity'].with_context(active_test=False).search_count([
            ('res_model', 'in', ('myndaris.food.site', 'myndaris.food.incident'))]))

    def test_reminder_disappears_with_the_normal_forms(self):
        self.site.reminder_time = 0
        self.env['myndaris.food.site']._cron_send_reminders()
        self._read(3)
        self._read(3)
        self.assertTrue(self.site.activity_ids)
        self.env['myndaris.food.cleaning'].with_user(self.cook).create({'task_id': self.task.id})
        self.site.invalidate_recordset()
        self.assertFalse(self.site.activity_ids)

    def test_reminder_needs_access(self):
        user = self.env['res.users'].with_context(no_reset_password=True).create(
            {'name': "Office", 'login': 'food_office'})
        with self.assertRaises(ValidationError):
            self.site.responsible_id = user

    def test_delete_old_records(self):
        old = self._read(9, date=fields.Datetime.now() - timedelta(days=800), corrective_action="Moved the food")
        old.write({'value': 8, 'correction_reason': "Typo"})
        incident, corrections = old.incident_ids, old.correction_ids
        recent = self._read(3)
        Site = self.env['myndaris.food.site']
        Site._cron_delete_old_records()
        self.assertTrue(old.exists(), "By default nothing is deleted")
        self.site.keep_months = '24'
        Site._cron_delete_old_records()
        self.assertFalse(old.exists() or incident.exists() or corrections.exists())
        self.assertTrue(recent.exists())
        self.assertIn("2 records", self.site.message_ids[0].body)

    def test_duplicate_premises_copies_the_plan(self):
        copy = self.site.copy()
        self.assertEqual(copy.name, "Test Bistro (copy)")
        self.assertEqual(copy.equipment_ids.mapped('name'), ["Test fridge"])
        self.assertEqual(copy.task_ids.mapped('name'), ["Worktops"])
        self.assertNotEqual(copy.task_ids, self.task)
        self.assertEqual(copy.pending_count, 3)
