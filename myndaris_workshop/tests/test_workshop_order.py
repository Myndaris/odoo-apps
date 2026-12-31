from datetime import date, datetime, timedelta

from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Command
from odoo.tests import tagged

from odoo.addons.myndaris_workshop.models.workshop_order import add_working_days

from .common import WorkshopCommon, binary_value, make_image


@tagged('post_install', '-at_install')
class TestWorkshopOrder(WorkshopCommon):

    def _upload(self, content=None, name="photo.png", res_id=0, **values):
        return self.env['ir.attachment'].create({
            'name': name, 'raw': make_image() if content is None else content,
            'res_model': 'myndaris.workshop.order', 'res_id': res_id, **values})

    def _render_receipt(self):
        return str(self.env['ir.actions.report']._render_qweb_html(
            'myndaris_workshop.report_workshop_receipt', self.order.ids)[0], 'utf-8')

    def test_reception(self):
        """The first customer is the owner, and the odometer and the reference are filled in."""
        self.assertRegex(self.order.name, r'^WO/\d{4}/\d{4,}$')
        self.assertEqual(self.order.display_name, f"1234 BBB · {self.order.name}")
        self.assertEqual(self.order.partner_id, self.partner)
        self.assertEqual(self.order.state, 'received')
        self.assertEqual(self.vehicle.odometer, 80000)

        vehicle_id = self.env['myndaris.workshop.vehicle'].name_create("5678 CCC")[0]
        order = self._create_order(
            vehicle_id=vehicle_id, partner_id=self.partner.id, reminder_consent=True)
        self.assertEqual(order.vehicle_id.partner_id, self.partner)
        self.assertTrue(order.vehicle_id.reminder_consent)

    def test_mechanic_works_without_sales(self):
        """A mechanic without access to Sales can work with a job that has estimates."""
        self._create_estimate()
        order = self.order.with_user(self.mechanic_user)
        view = self.env.ref('myndaris_workshop.workshop_order_view_form')
        spec = self.env['myndaris.workshop.order'].with_user(self.mechanic_user).get_view(view.id)
        self.assertNotIn('sale_order_ids', spec['arch'])
        self.assertEqual(order.read(['estimate_state'])[0]['estimate_state'], 'draft')
        with self.assertRaises(AccessError):
            order.read(['amount_accepted'])
        order.diagnosis = "Worn brake pads"
        self._set_stage(order, 'ready')
        self.assertEqual(self.order.state, 'ready')
        with self.assertRaises(AccessError):
            order.unlink()

    def test_manager_sets_products_and_prices(self):
        manager = self._create_user('workshop_manager', 'myndaris_workshop.group_workshop_manager')
        self.labour.with_user(manager).list_price = 52
        self.assertEqual(self.labour.list_price, 52)
        part = self.env['product.product'].with_user(manager).create({
            'name': "Clutch kit", 'list_price': 180,
            'categ_id': self.env.ref('myndaris_workshop.product_category_parts').id})
        self.service.with_user(manager).part_ids = [Command.create({'product_id': part.id})]
        self.assertIn(part, self.service.part_ids.product_id)

    def test_photos(self):
        photo = self._upload()
        self.order.photo_ids = photo
        self.assertEqual(photo.res_id, self.order.id)
        self.assertEqual(len(self.order._get_receipt_photos()), 1)
        self.order.photo_ids = [(3, photo.id)]
        self.assertFalse(photo.exists(), "A photo removed from the job order is deleted")

    def test_photos_refused(self):
        with self.assertRaises(UserError):
            self.order.photo_ids = self._upload(b"plain text", "notes.txt")
        with self.assertRaises(UserError):
            self.order.photo_ids = self._upload(
                b'<svg xmlns="http://www.w3.org/2000/svg"/>', "drawing.svg", mimetype='image/svg+xml')
        # A photo of another record cannot be taken: the job order would give access to it.
        with self.assertRaises(UserError):
            self.order.photo_ids = self._upload(res_id=self._create_order().id)
        with self.assertRaises(UserError):
            self.order.photo_ids = self._upload(res_model='res.partner', res_id=self.partner.id)

    def test_estimate_from_common_jobs(self):
        self.order.service_ids = self.service
        self.order.with_user(self.adviser).action_create_estimate()
        estimate = self.order.sale_order_ids
        self.assertEqual(estimate.partner_id, self.partner)
        self.assertEqual(estimate.origin, self.order.name)
        self.assertTrue(estimate.require_signature)
        self.assertEqual(estimate.validity_date, add_working_days(fields.Date.today(), 15))
        self.assertEqual(
            estimate.order_line.product_id, self.labour | self.service.part_ids.product_id)
        labour_line = estimate.order_line[0]
        self.assertEqual(labour_line.name, "Labour: Oil and filter change")
        self.assertEqual(labour_line.product_uom_qty, 0.5)
        self.assertTrue(estimate.myndaris_workshop_unpriced, "The parts have no price yet")
        estimate.order_line.price_unit = 10
        self.assertFalse(estimate.myndaris_workshop_unpriced)
        # The jobs are only added to the first estimate.
        self.order.with_user(self.adviser).action_create_estimate()
        self.assertFalse((self.order.sale_order_ids - estimate).order_line)

    def test_estimate_moves_the_job(self):
        estimate = self._create_estimate(myndaris_workshop_days=3)
        self.assertEqual(self.order.estimate_state, 'draft')
        estimate.action_quotation_sent()
        self.assertEqual(self.order.state, 'approval')
        self.assertEqual(self.order.estimate_state, 'sent')
        self.assertIn(self.order, self.env['myndaris.workshop.order'].search(
            [('estimate_state', '=', 'sent')]))
        estimate.action_confirm()
        self.assertEqual(self.order.state, 'progress')
        self.assertEqual(self.order.estimate_state, 'sale')
        self.assertEqual(self.order.amount_accepted, estimate.amount_total)
        self.assertEqual(self.order.date_promised, self.order._get_delivery_date(3))
        self.assertEqual(self.order.task_ids.sale_line_id, estimate.order_line)
        self.assertEqual(self.order.task_ids.name, estimate.order_line.product_id.name)
        self.assertEqual(self.order.planned_hours, 2)
        with self.assertRaises(UserError):
            self.order.unlink()

    def test_estimate_does_not_move_back(self):
        """An additional estimate of a job in progress leaves it where it is."""
        self._set_stage(self.order, 'progress')
        estimate = self._create_estimate()
        estimate.action_quotation_sent()
        self.assertEqual(self.order.state, 'progress')
        estimate._action_cancel()
        self.assertEqual(self.order.state, 'progress')
        self.assertEqual(self.order.estimate_state, 'cancel')

    def test_estimate_after_the_work(self):
        """A job without a written estimate is invoiced with one created when it is ready."""
        self.order.write({'estimate_waived': True, 'date_promised': datetime(2026, 5, 4, 16)})
        self._set_stage(self.order, 'ready')
        estimate = self._create_estimate(myndaris_workshop_days=3)
        estimate.action_quotation_sent()
        estimate.action_confirm()
        self.assertTrue(self.order.can_invoice)
        self.assertEqual(self.order.state, 'ready')
        self.assertFalse(self.order.task_ids)
        self.assertEqual(self.order.date_promised, datetime(2026, 5, 4, 16))

    def test_estimate_after_the_delivery(self):
        """The bill of a delivered job shows that there was work, and gives the warranty."""
        self._set_stage(self.order, 'delivered')
        self.assertFalse(self.order.warranty_until)
        self._create_estimate().action_confirm()
        self.assertEqual(self.order.state, 'delivered')
        self.assertTrue(self.order.can_invoice)
        self.assertTrue(self.order.warranty_until)

    def test_cancelled_estimate_deletes_its_tasks(self):
        estimate = self._create_estimate()
        estimate.order_line = [
            Command.create({'product_id': self.labour.id, 'product_uom_qty': 1})]
        estimate.action_confirm()
        started, not_started = self.order.task_ids
        started.spent_hours = 1
        other = self.env['myndaris.workshop.task'].create({'order_id': self.order.id, 'name': "Wash"})
        estimate._action_cancel()
        self.assertFalse(not_started.exists())
        self.assertEqual(self.order.task_ids, started | other)

    def test_salesperson_with_own_documents(self):
        """Without access to the estimates of the others, the work goes on and the reason is told."""
        groups = 'myndaris_workshop.group_workshop_user,sales_team.group_sale_salesman'
        first, second = (self._create_user(login, groups) for login in ('own_first', 'own_second'))
        self.partner.user_id = self.adviser
        self.order.service_ids = self.service

        action = self.order.with_user(first).action_create_estimate()
        estimate = self.env['sale.order'].browse(action['res_id'])
        self.assertEqual(estimate.user_id, first)
        self.assertTrue(estimate.order_line)
        estimate.order_line.price_unit = 10
        estimate.action_confirm()

        self.env.invalidate_all()
        order = self.order.with_user(second)
        self.assertFalse(order.sale_order_ids)
        self.assertEqual(order.estimate_count, 1)
        self.assertTrue(order.can_invoice)
        with self.assertRaisesRegex(UserError, "own_first"):
            order.action_create_invoice()
        action = order.action_create_estimate()
        self.assertFalse(
            self.env['sale.order'].browse(action['res_id']).order_line,
            "The common jobs are already in the first estimate")
        self.assertEqual(self.order.estimate_state, 'draft')

        self.env.invalidate_all()
        action = self.order.with_user(first).action_create_invoice()
        self.assertEqual(action['context']['active_ids'], estimate.ids)

    def test_working_days(self):
        friday = date(2026, 1, 2)
        self.assertEqual(add_working_days(friday, 1), date(2026, 1, 5))
        self.assertEqual(add_working_days(friday, 12), date(2026, 1, 20))

    def test_delivery_date(self):
        """The delivery is at 18:00 in the time zone of the workshop, also in winter."""
        self.adviser.tz = 'Europe/Madrid'
        with freeze_time('2026-01-01 23:30:00'):  # already Friday 2 in Madrid
            self.assertEqual(self.order._get_delivery_date(1), datetime(2026, 1, 5, 17))
        with freeze_time('2026-07-01 10:00:00'):
            self.assertEqual(self.order._get_delivery_date(1), datetime(2026, 7, 2, 16))

    def test_ready_mail(self):
        self._set_stage(self.order, 'ready')
        self.assertTrue(self.order.date_ready)
        self.assertTrue(self.order.ready_notified_on)
        messages = self.order.message_ids.filtered(lambda m: self.partner in m.partner_ids)
        self.assertEqual(len(messages), 1)
        self.assertIn("1234 BBB", messages.subject)
        # Going back and forth on the board does not send it again.
        self._set_stage(self.order, 'progress')
        self._set_stage(self.order, 'ready')
        self.assertEqual(
            len(self.order.message_ids.filtered(lambda m: self.partner in m.partner_ids)), 1)

    def test_ready_without_mail(self):
        self.partner.email = False
        self._set_stage(self.order, 'ready')
        self.assertFalse(self.order.ready_notified_on)
        with self.assertRaises(UserError):
            self.order.action_send_ready_mail()
        self.order.action_customer_told()
        self.assertTrue(self.order.ready_notified_on)

        self.partner.email = 'customer@example.com'
        self.company.myndaris_workshop_ready_mail = False
        order = self._create_order()
        self._set_stage(order, 'ready')
        self.assertFalse(order.ready_notified_on)

    def test_warranty(self):
        self.order.write({'estimate_waived': True, 'date_delivered': False})
        self._set_stage(self.order, 'delivered')
        self.order.date_delivered = fields.Datetime.now()
        self.assertEqual(self.order.odometer_out, 80000)
        self.assertEqual(self.order.warranty_odometer, 82000)
        self.assertGreater(self.order.warranty_until, fields.Date.today() + timedelta(days=88))

        now = fields.Datetime.now() + timedelta(minutes=5)
        order = self._create_order(date_in=now, odometer_in=81000)
        self.assertEqual(order.warranty_order_id, self.order)
        self.assertEqual(order.last_odometer, 80000)
        self.assertFalse(self._create_order(date_in=now, odometer_in=82001).warranty_order_id)
        self.assertFalse(
            self._create_order(date_in=now + timedelta(days=120), odometer_in=81000).warranty_order_id)

        # A job that comes back to the workshop has no warranty until it is delivered again.
        self._set_stage(self.order, 'progress')
        self.assertFalse(self.order.warranty_until or self.order.date_delivered)

    def test_warranty_follows_the_delivery(self):
        self.order.write({'estimate_waived': True, 'date_in': datetime(2026, 1, 1, 9)})
        self._set_stage(self.order, 'delivered')
        self.order.date_delivered = datetime(2026, 1, 2, 12)
        self.assertEqual(self.order.warranty_until, date(2026, 4, 2))
        self.order.odometer_out = 80500
        self.assertEqual(self.order.warranty_odometer, 82500)
        # A warranty written by hand stays.
        self.order.warranty_until = date(2027, 1, 1)
        self.order.write({'date_delivered': datetime(2026, 1, 3, 12), 'odometer_out': 80600})
        self.assertEqual(self.order.warranty_until, date(2027, 1, 1))
        self.assertEqual(self.order.warranty_odometer, 82600)

    def test_warranty_written_before_the_delivery(self):
        """A longer warranty without a limit of distance does not get the one of the settings."""
        self.order.write({'estimate_waived': True, 'warranty_until': date(2030, 1, 1)})
        self._set_stage(self.order, 'delivered')
        self.assertEqual(self.order.warranty_until, date(2030, 1, 1))
        self.assertFalse(self.order.warranty_odometer)

    def test_warranty_industrial(self):
        self.vehicle.vehicle_type = 'industrial'
        self.order.estimate_waived = True
        self.assertIn("15 days", self.order._get_warranty_text())
        self.order.date_in = datetime(2026, 1, 1, 9)
        self.order.date_delivered = datetime(2026, 1, 2, 12)
        self._set_stage(self.order, 'delivered')
        self.assertEqual(self.order.warranty_until, date(2026, 1, 17))

    def test_no_warranty_without_work(self):
        """A vehicle collected without any repair has no warranty."""
        self._set_stage(self.order, 'delivered')
        self.assertFalse(self.order.warranty_until)

    def test_tasks_clock(self):
        task = self.env['myndaris.workshop.task'].with_user(self.mechanic_user).create({
            'order_id': self.order.id, 'name': "Brakes"})
        task.action_start()
        task.started_at = fields.Datetime.now() - timedelta(hours=1, minutes=30)
        task.done = True
        self.assertFalse(task.started_at)
        self.assertAlmostEqual(task.spent_hours, 1.5, places=1)
        self.assertAlmostEqual(self.order.spent_hours, 1.5, places=1)

    def test_clock_stops_when_ready(self):
        task = self.env['myndaris.workshop.task'].create({
            'order_id': self.order.id, 'name': "Brakes", 'planned_hours': 2})
        task.action_start()
        task.started_at = fields.Datetime.now() - timedelta(hours=3)
        self._set_stage(self.order, 'ready')
        self.assertFalse(task.started_at)
        self.assertAlmostEqual(task.spent_hours, 3, places=1)

    def test_mechanic_of_the_tasks(self):
        """The mechanic assigned to the job later gets the tasks without a mechanic."""
        Mechanic = self.env['myndaris.workshop.mechanic']
        first, second = Mechanic.create([{'name': "First"}, {'name': "Second"}])
        tasks = self.env['myndaris.workshop.task'].create([
            {'order_id': self.order.id, 'name': "Brakes"},
            {'order_id': self.order.id, 'name': "Oil", 'mechanic_id': second.id}])
        self.assertFalse(tasks[0].mechanic_id)
        self.order.mechanic_id = first
        self.assertEqual(tasks.mapped('mechanic_id'), first | second)
        self.assertEqual(tasks[1].mechanic_id, second)

    def test_constraints(self):
        with self.assertRaises(ValidationError):
            self.order.odometer_in = -1
        with self.assertRaises(ValidationError):
            self.order.odometer_out = 79999
        with self.assertRaises(ValidationError):
            self.order.date_delivered = self.order.date_in - timedelta(days=1)
        with self.assertRaises(ValidationError):
            self.company.myndaris_workshop_warranty_months = -1

    def test_receipt(self):
        self.order.write({
            'signature': binary_value(make_image()), 'signed_by': "Workshop Customer",
            'photo_ids': self._upload(), 'estimate_waived': True, 'authorised_amount': 150})
        self.assertTrue(self.order.signed_on)
        self.assertIn("expected delivery", self.order.receipt_missing)
        self.assertNotIn("address of the customer", self.order.receipt_missing)
        html = self._render_receipt()
        for text in (
            "1234 BBB", "Norden Ibex", "80,000 km", "Noise when braking", "Main Street 1",
            "I give up the written estimate", "I want the replaced parts back", "3 months or 2,000 km",
            "data:image/jpeg;base64,",
        ):
            self.assertIn(text, html)

    def test_signed_decisions(self):
        """What the customer has signed cannot change without a new signature."""
        signature = binary_value(make_image())
        self.order.write({'estimate_waived': True, 'authorised_amount': 100})
        self.order.write({'signature': signature, 'signed_by': "Workshop Customer"})
        for values in ({'authorised_amount': 500}, {'road_test_accepted': True}, {'signed_by': "Other"}):
            with self.subTest(values=values), self.assertRaises(UserError):
                self.order.write(values)
        # The rest of the job order can change, and saving the same values is not a change.
        self.order.write({'authorised_amount': 100, 'request': "Noise when braking and turning"})
        self.assertTrue(self.order.signed_on)

        self.order.action_sign_again()
        self.assertFalse(self.order.signature or self.order.signed_on)
        self.order.authorised_amount = 500
        self.order.signature = signature
        self.assertTrue(self.order.signed_on)

    def test_receipt_price(self):
        """An estimate made after the signature is not printed above it."""
        estimate = self._create_estimate()
        estimate.action_quotation_sent()
        self.assertIn("as in the estimate", self._render_receipt())
        self.order.write({'signature': binary_value(make_image()), 'signed_by': "Workshop Customer"})
        self.order.signed_on = estimate.create_date + timedelta(minutes=1)
        self.assertIn("as in the estimate", self._render_receipt())
        self.order.signed_on = estimate.create_date - timedelta(minutes=1)
        self.assertNotIn("as in the estimate", self._render_receipt())

    def test_documents_of_the_estimate(self):
        estimate = self._create_estimate(myndaris_workshop_days=4)
        html = str(self.env['ir.actions.report']._render_qweb_html(
            'sale.report_saleorder', estimate.ids)[0], 'utf-8')
        self.assertIn("1234 BBB", html)
        self.assertIn("I accept the estimate", html)
        self.assertRegex(html, r"4</span>\s*working days")
        other = self.env['sale.order'].create({'partner_id': self.partner.id})
        html = str(self.env['ir.actions.report']._render_qweb_html(
            'sale.report_saleorder', other.ids)[0], 'utf-8')
        self.assertNotIn("I accept the estimate", html, "The other quotations do not change")

    def test_clean_photos(self):
        self.order.write({
            'signature': binary_value(make_image()), 'signed_by': "Workshop Customer",
            'photo_ids': self._upload(), 'date_in': datetime(2020, 1, 1)})
        self._set_stage(self.order, 'delivered')
        self.order.date_delivered = datetime(2020, 1, 2)
        Order = self.env['myndaris.workshop.order']
        Order._cron_clean_photos()
        self.assertTrue(self.order.photo_ids, "By default nothing is deleted")
        self.company.myndaris_workshop_photo_months = 24
        Order._cron_clean_photos()
        self.assertFalse(self.order.photo_ids or self.order.signature or self.order.signed_by)

    def test_clean_photos_not_delivered(self):
        """The archived job orders without a delivery count from the reception."""
        self.company.myndaris_workshop_photo_months = 24
        self.order.write({'photo_ids': self._upload(), 'date_in': datetime(2020, 1, 1)})
        Order = self.env['myndaris.workshop.order']
        Order._cron_clean_photos()
        self.assertTrue(self.order.photo_ids, "The vehicle is still in the workshop")
        self.order.active = False
        Order._cron_clean_photos()
        self.assertFalse(self.order.photo_ids)

    def test_clean_photos_never_saved(self):
        photo = self._upload()
        self.order.photo_ids = self._upload()
        Order = self.env['myndaris.workshop.order']
        Order._cron_clean_photos()
        self.assertTrue(photo.exists(), "The job order may still be open and not saved")
        with freeze_time(fields.Datetime.now() + timedelta(days=2)):
            Order._cron_clean_photos()
        self.assertFalse(photo.exists())
        self.assertTrue(self.order.photo_ids)

    def test_settings_labour_price(self):
        settings = self.env['res.config.settings'].create({})
        self.assertEqual(settings.myndaris_workshop_labour_price, self.labour.list_price)
        settings.myndaris_workshop_labour_price = 52
        settings.set_values()
        self.assertEqual(self.labour.list_price, 52)
