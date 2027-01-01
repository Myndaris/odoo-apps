from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, new_test_user, tagged

from .common import FoodSafetyCommon


@tagged('post_install', '-at_install')
class TestFoodRecords(FoodSafetyCommon):

    def test_reading_keeps_who_when_and_limits(self):
        reading = self._read(3.2, staff_id=self.staff.id)
        self.assertEqual(reading.user_id, self.cook)
        self.assertEqual(reading.done_by, "Alex Romero")
        self.assertEqual(reading.site_id, self.site)
        self.assertFalse(reading.is_out_of_range)
        self.staff.name = "Another name"
        self.fridge.write({'limit_max': 2})
        self.assertEqual(reading.done_by, "Alex Romero", "Renaming the person does not change old records")
        self.assertEqual(reading.limit_max, 4, "Changing the plan does not change old records")
        self.assertFalse(reading.is_out_of_range)

    def test_client_cannot_choose_automatic_data(self):
        reading = self._read(9, user_id=self.manager.id, done_by="Somebody", limit_max=50, is_out_of_range=False,
                             corrective_action="Moved the food")
        self.assertEqual(reading.user_id, self.cook)
        self.assertEqual(reading.done_by, self.cook.name)
        self.assertEqual(reading.limit_max, 4)
        self.assertTrue(reading.is_out_of_range)

    def test_limits(self):
        Equipment = self.env['myndaris.food.equipment']
        freezer = Equipment.create({
            'name': "Freezer", 'site_id': self.site.id, 'limit_type': 'max', 'limit_max': -18})
        hot = Equipment.create({'name': "Hot", 'site_id': self.site.id, 'limit_type': 'min', 'limit_min': 63})
        for equipment, value, wrong in (
            (self.fridge, 0, False), (self.fridge, 4, False), (self.fridge, 4.1, True), (self.fridge, -0.1, True),
            (freezer, -18, False), (freezer, -25, False), (freezer, -17.9, True),
            (hot, 63, False), (hot, 90, False), (hot, 62.9, True),
        ):
            reading = self.env['myndaris.food.reading'].create({
                'equipment_id': equipment.id, 'value': value, 'corrective_action': "Something"})
            self.assertEqual(reading.is_out_of_range, wrong, f"{equipment.name} {value}")
        with self.assertRaises(ValidationError):
            self.fridge.limit_min = 10

    def test_out_of_range_needs_corrective_action_and_opens_incident(self):
        with self.assertRaises(ValidationError):
            self._read(9.5)
        with self.assertRaises(ValidationError):
            self._read(9.5, corrective_action="   ")
        reading = self._read(9.5, corrective_action="Moved the food to the other fridge")
        incident = reading.incident_ids
        self.assertEqual(len(incident), 1)
        self.assertEqual(incident.corrective_action, "Moved the food to the other fridge")
        self.assertEqual(incident.state, 'open')
        self.assertEqual(incident.responsible_id, self.manager)
        self.assertEqual(incident.sudo().activity_ids.user_id, self.manager)

    def test_blank_value_is_not_zero(self):
        Reading = self.env['myndaris.food.reading'].with_user(self.cook)
        for vals in ({}, {'value': False}, {'value_text': False, 'value': 0}, {'value_text': "  "}, {'value_text': "abc"}):
            with self.assertRaises(ValidationError, msg=str(vals)), self.cr.savepoint():
                Reading.create({'equipment_id': self.fridge.id, **vals})
        self.assertEqual(self._read(0).value, 0, "A real 0 is saved")
        for text, value in (("0", 0), ("3,5", 3.5), (" 2.75 ", 2.8), ("-1", -1), ("\u2212 18,5", -18.5)):
            reading = Reading.create({
                'equipment_id': self.fridge.id, 'value_text': text, 'corrective_action': "Something"})
            self.assertAlmostEqual(reading.value, value, msg=text)
        reading.write({'value_text': "2", 'correction_reason': "Typo"})
        self.assertEqual(reading.value, 2)
        reading.write({'value_text': False, 'note': "Second look", 'correction_reason': "A note"})
        self.assertEqual(reading.value, 2)
        with Form(Reading) as form:
            form.equipment_id = self.fridge
            form.value_text = "9,5"
            self.assertTrue(form.is_out_of_range)
            form.corrective_action = "Moved the food"
        self.assertEqual(form.record.value, 9.5)

    def test_correction_needs_reason_and_keeps_previous_value(self):
        reading = self._read(3)
        with self.assertRaises(UserError), self.cr.savepoint():
            reading.write({'value': 2})
        self.assertEqual(reading.value, 3)
        reading.write({'value': 2, 'correction_reason': "I typed it wrong", 'correcting': True})
        self.assertEqual(reading.value, 2)
        correction = reading.correction_ids
        self.assertEqual((correction.old_value, correction.new_value), ("3.0", "2.0"))
        self.assertEqual(correction.reason, "I typed it wrong")
        self.assertEqual(correction.user_id, self.cook)
        self.assertTrue(reading.is_corrected)
        self.assertFalse(reading.correction_reason)

    def test_correction_out_of_range(self):
        reading = self._read(3)
        with self.assertRaises(ValidationError), self.cr.savepoint():
            reading.write({'value': 12, 'correction_reason': "It was 12"})
        reading.write({'value': 12, 'correction_reason': "It was 12", 'corrective_action': "Called the technician"})
        self.assertEqual(len(reading.incident_ids), 1)

    def test_fixed_data_cannot_be_corrected(self):
        reading = self._read(3)
        other = self.fridge.copy()
        for vals in ({'equipment_id': other.id}, {'user_id': self.manager.id}, {'limit_max': 90}, {'done_by': "X"},
                     {'is_out_of_range': True}, {'site_id': other.site_id.id}):
            with self.assertRaises(UserError, msg=str(vals)), self.cr.savepoint():
                reading.with_user(self.manager).write({**vals, 'correction_reason': "Because"})

    def test_nobody_deletes_records_or_corrections(self):
        reading = self._read(3)
        reading.write({'value': 2, 'correction_reason': "Typo"})
        for user in (self.cook, self.manager, self.env.ref('base.user_admin')):
            with self.assertRaises(AccessError):
                reading.with_user(user).unlink()
            with self.assertRaises(AccessError):
                reading.correction_ids.with_user(user).unlink()
            with self.assertRaises(AccessError):
                reading.correction_ids.with_user(user).write({'old_value': "9"})
            with self.assertRaises(AccessError):
                self.env['myndaris.food.correction'].with_user(user).create({
                    'res_model': 'myndaris.food.reading', 'res_id': reading.id, 'site_id': self.site.id})

    def test_users_correct_only_their_records(self):
        reading = self._read(3)
        self.assertEqual(reading.with_user(self.other_cook).value, 3)
        self.assertEqual(
            [reading.with_user(user).can_correct for user in (self.cook, self.other_cook, self.manager)],
            [True, False, True])
        with self.assertRaises(AccessError):
            reading.with_user(self.other_cook).write({'value': 2, 'correction_reason': "Not mine"})
        reading.with_user(self.manager).write({'value': 2, 'correction_reason': "Checked with the cook"})
        self.assertEqual(reading.value, 2)

    def test_cleaning_day_and_name(self):
        """After midnight in Madrid it is already the next day, even if it is not in UTC."""
        cleaning = self.env['myndaris.food.cleaning'].with_user(self.cook).create({
            'task_id': self.task.id, 'date': '2026-06-01 22:30:00', 'day': '2020-01-01'})
        self.assertEqual(str(cleaning.day), '2026-06-02')
        self.assertEqual(cleaning.display_name, "Worktops")
        cleaning.write({'is_void': True, 'correction_reason': "Wrong task"})
        self.assertEqual(cleaning.correction_ids.record_name, "Test kitchen: Worktops")
        with self.assertRaises(UserError):
            cleaning.write({'day': '2026-06-03', 'correction_reason': "Another day"})

    def test_future_date_and_late_record(self):
        with self.assertRaises(ValidationError):
            self._read(3, date=fields.Datetime.now() + timedelta(hours=2))
        self.assertFalse(self._read(3).is_late)
        self.assertTrue(self._read(3, date=fields.Datetime.now() - timedelta(hours=5)).is_late)

    def test_reception(self):
        vals = {
            'product_name': "Chicken", 'goods_type_id': self.goods_type.id, 'supplier_id': self.supplier.id,
            'site_id': self.site.id, 'packaging': 'ok', 'labelling': 'ok', 'temperature': 3, 'lot': "L-1"}
        Reception = self.env['myndaris.food.reception'].with_user(self.cook)
        good = Reception.create(vals)
        self.assertFalse(good.has_problem)
        self.assertFalse(good.incident_ids)
        for problem in ({'temperature': 8}, {'packaging': 'bad'}, {'labelling': 'bad'},
                        {'expiry_date': fields.Date.today() - timedelta(days=3)}):
            with self.assertRaises(ValidationError, msg=str(problem)), self.cr.savepoint():
                Reception.create({**vals, **problem})
            bad = Reception.create({**vals, **problem, 'decision': 'rejected', 'corrective_action': "Sent back"})
            self.assertTrue(bad.has_problem)
            self.assertEqual(bad.incident_ids.corrective_action, "Sent back")
        good.write({'lot': "L-2", 'correction_reason': "Wrong batch"})
        self.assertEqual(good.correction_ids.old_value, "L-1")
        dry = self.env['myndaris.food.goods.type'].create({'name': "Dry", 'has_temperature': False})
        self.assertFalse(Reception.create({**vals, 'goods_type_id': dry.id, 'temperature': 25}).has_problem)
        # A temperature that nobody has typed is not a 0
        del vals['temperature']
        for blank in ({}, {'temperature': False}, {'temperature_text': False}):
            with self.assertRaises(ValidationError, msg=str(blank)), self.cr.savepoint():
                Reception.create({**vals, **blank})
        self.assertEqual(Reception.create({**vals, 'temperature_text': "0"}).temperature, 0)
        self.assertTrue(Reception.create({**vals, 'goods_type_id': dry.id}))

    def test_reception_from_a_new_supplier(self):
        """The kitchen staff cannot create contacts: the name is enough."""
        with Form(self.env['myndaris.food.reception'].with_user(self.cook)) as form:
            form.product_name = "Hake"
            form.goods_type_id = self.goods_type
            form.supplier_name = "Blue Coast"
            form.temperature_text = "1,5"
            form.packaging = 'ok'
            form.labelling = 'ok'
        self.assertEqual((form.record.supplier_name, form.record.temperature), ("Blue Coast", 1.5))
        self.assertFalse(form.record.supplier_id)
        reception = form.record
        reception.write({'supplier_id': self.supplier.id, 'correction_reason': "It is one of our contacts"})
        self.assertEqual(reception.supplier_name, "Green Farm")
        self.supplier.name = "Green Farm and Sons"
        self.assertEqual(reception.supplier_name, "Green Farm", "The record does not change with the contact")

    def test_rejected_goods_need_a_reason(self):
        vals = {
            'product_name': "Chicken", 'goods_type_id': self.goods_type.id, 'supplier_name': "Green Farm",
            'site_id': self.site.id, 'packaging': 'ok', 'labelling': 'ok', 'temperature': 3, 'decision': 'rejected'}
        Reception = self.env['myndaris.food.reception'].with_user(self.cook)
        with self.assertRaises(ValidationError), self.cr.savepoint():
            Reception.create(vals)
        rejected = Reception.create({**vals, 'corrective_action': "We had not ordered it"})
        self.assertEqual(rejected.incident_ids.corrective_action, "We had not ordered it")

    def test_incident_flow(self):
        incident = self.env['myndaris.food.incident'].with_user(self.cook).create({
            'name': "Broken glass near the salads", 'site_id': self.site.id})
        incident.description = "At noon"
        incident.description = "At one o'clock"
        self.assertEqual(incident.correction_ids.mapped('old_value'), ["At noon", ''])
        with self.assertRaises(UserError):
            incident.action_close()
        with self.assertRaises(UserError):
            incident.with_user(self.manager).action_close()
        with self.assertRaises(UserError):
            incident.with_user(self.manager).write({'state': 'closed'})
        incident.corrective_action = "Threw away the salads"
        incident.with_user(self.manager).action_close()
        self.assertEqual((incident.state, incident.closed_by_id), ('closed', self.manager))
        self.assertFalse(incident.sudo().activity_ids)
        with self.assertRaises(UserError):
            incident.write({'corrective_action': "Something else"})
        incident.with_user(self.manager).action_reopen()
        incident.corrective_action = "Threw away the salads and the bread"

    def test_open_incidents_come_first(self):
        Incident = self.env['myndaris.food.incident'].with_user(self.manager)
        vals = {'site_id': self.site.id, 'corrective_action': "Cleaned it"}
        pending = Incident.create({**vals, 'name': "Broken glass", 'date': '2026-06-01 10:00:00'})
        done = Incident.create({**vals, 'name': "Broken lamp", 'date': '2026-06-02 10:00:00'})
        done.action_close()
        self.assertEqual(Incident.search([('id', 'in', (pending + done).ids)]), pending + done)

    def test_only_managers_put_incidents_aside(self):
        reading = self._read(9, corrective_action="Moved the food")
        incident = reading.incident_ids
        vals = {'is_void': True, 'correction_reason': "Not a real one"}
        for user in (self.cook, self.other_cook):
            with self.assertRaises(UserError):
                incident.with_user(user).write(vals)
        with self.assertRaises(UserError):
            incident.with_user(self.manager).write(vals)  # the reading is still out of range
        reading.write({'is_void': True, 'correction_reason': "Another fridge"})
        with self.assertRaises(UserError), self.cr.savepoint():
            incident.with_user(self.manager).write({'is_void': True})
        incident.with_user(self.manager).write(vals)
        self.assertEqual(incident.correction_ids.reason, "Not a real one")
        self.assertFalse(incident.sudo().activity_ids)
        incident.with_user(self.manager).write({'is_void': False, 'correction_reason': "It was real"})
        self.assertEqual(incident.sudo().activity_ids.user_id, self.manager)

    def test_incident_activity_follows_the_person_in_charge(self):
        incident = self.env['myndaris.food.incident'].with_user(self.cook).create({
            'name': "Broken glass", 'site_id': self.site.id, 'corrective_action': "Cleaned it"})
        second = new_test_user(self.env, 'food_second_manager', groups='myndaris_food_safety.group_food_manager')
        todo = incident.sudo().activity_schedule(
            'mail.mail_activity_data_todo', summary="Buy new glasses", user_id=self.manager.id)
        incident.responsible_id = second
        self.assertEqual((incident.sudo().activity_ids - todo).user_id, second)
        incident.with_user(self.manager).action_close()
        self.assertEqual(incident.sudo().activity_ids, todo, "The activities of other people are not touched")
        incident.with_user(self.manager).action_reopen()
        self.assertEqual((incident.sudo().activity_ids - todo).user_id, second)

    def test_no_access_without_role(self):
        user = self.env['res.users'].with_context(no_reset_password=True).create(
            {'name': "Office", 'login': 'food_office'})
        for model in ('site', 'reading', 'dish', 'correction', 'closure'):
            with self.assertRaises(AccessError):
                self.env[f'myndaris.food.{model}'].with_user(user).search([])

    def test_other_company_is_not_visible(self):
        company = self.env['res.company'].create({'name': "Another company"})
        site = self.env['myndaris.food.site'].create({
            'name': "Another", 'company_id': company.id, 'responsible_id': self.manager.id})
        equipment = self.env['myndaris.food.equipment'].create({'name': "Fridge", 'site_id': site.id})
        reading = self.env['myndaris.food.reading'].create({'equipment_id': equipment.id, 'value': 2})
        self.assertFalse(self.env['myndaris.food.site'].with_user(self.manager).search([('id', '=', site.id)]))
        self.assertFalse(self.env['myndaris.food.reading'].with_user(self.manager).search([('id', '=', reading.id)]))
        with self.assertRaises(AccessError):
            self.env['myndaris.food.site'].with_user(self.cook).board_save_reading(equipment.id, 2)
