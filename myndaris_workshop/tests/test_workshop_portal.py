import base64
import json

from odoo.fields import Command
from odoo.tests import HttpCase, tagged

from odoo.addons.sale.tests.common import TestSaleCommon

from .common import WorkshopCommon, make_image


@tagged('post_install', '-at_install')
class TestWorkshopPortal(WorkshopCommon, HttpCase):

    def test_stop_reminders(self):
        self.vehicle.reminder_consent = True
        url = f"/workshop/reminders/{self.vehicle.id}/{self.vehicle._get_reminder_token()}"
        page = self.url_open(url)
        self.assertEqual(page.status_code, 200)
        self.assertIn("1234 BBB", page.text)
        self.assertTrue(self.vehicle.reminder_consent, "Opening the link does not change anything")

        token = page.text.split('name="csrf_token" value="')[1].split('"')[0]
        page = self.url_open(url, data={'csrf_token': token})
        self.assertIn("You will not receive reminders", page.text)
        self.vehicle.invalidate_recordset()
        self.assertFalse(self.vehicle.reminder_consent)

    def test_stop_reminders_wrong_token(self):
        self.vehicle.reminder_consent = True
        token = self.vehicle._get_reminder_token()
        for path in (f"{self.vehicle.id}/wrong", f"{self.vehicle.id}/%C3%B1", f"{self.vehicle.id + 1000}/{token}"):
            self.assertEqual(self.url_open(f"/workshop/reminders/{path}").status_code, 404)

    def test_accept_online(self):
        estimate = self._create_estimate()
        self.order.diagnosis = "The front brake pads are worn"
        estimate.action_quotation_sent()
        page = self.url_open(estimate.get_portal_url())
        self.assertIn("1234 BBB", page.text)
        self.assertIn("The front brake pads are worn", page.text)

        result = self.url_open(
            f"/my/orders/{estimate.id}/accept",
            data=json.dumps({'params': {
                'access_token': estimate.access_token, 'name': "Workshop Customer",
                'signature': base64.b64encode(make_image()).decode()}}),
            headers={'Content-Type': 'application/json'}).json()
        self.assertTrue(result['result'].get('force_refresh'), result)
        self.env.invalidate_all()
        self.assertEqual(estimate.state, 'sale')
        self.assertEqual(self.order.state, 'progress')
        self.assertTrue(self.order.task_ids)
        message = self.order.message_ids.filtered(lambda m: "accepted the estimate" in (m.body or ""))
        self.assertEqual(message.author_id, self.partner)
        self.assertEqual(message.partner_ids, self.adviser.partner_id)

    def test_decline_online(self):
        estimate = self._create_estimate()
        estimate.action_quotation_sent()
        page = self.url_open(estimate.get_portal_url())
        token = page.text.split('csrf_token: "')[1].split('"')[0]
        self.url_open(
            f"/my/orders/{estimate.id}/decline?access_token={estimate.access_token}",
            data={'csrf_token': token, 'decline_message': "Too expensive"})
        self.env.invalidate_all()
        self.assertEqual(estimate.state, 'cancel')
        self.assertEqual(self.order.state, 'approval')
        self.assertEqual(self.order.estimate_state, 'cancel')
        self.assertTrue(self.order.message_ids.filtered(lambda m: "has declined" in (m.body or "")))


@tagged('post_install', '-at_install')
class TestWorkshopInvoice(TestSaleCommon):

    @classmethod
    def get_default_groups(cls):
        return super().get_default_groups() | cls.env.ref('myndaris_workshop.group_workshop_manager')

    def test_invoice(self):
        """The invoice of the accepted estimate shows the vehicle and the recommendations."""
        vehicle = self.env['myndaris.workshop.vehicle'].create({
            'license_plate': "4321 DDD", 'partner_id': self.partner_a.id})
        order = self.env['myndaris.workshop.order'].create({
            'vehicle_id': vehicle.id, 'odometer_in': 1000, 'recommendations': "Rear tyres worn"})
        order.action_create_estimate()
        estimate = order.sale_order_ids
        estimate.order_line = [Command.create({
            'product_id': self.env.ref('myndaris_workshop.product_labour').id, 'price_unit': 50})]
        estimate.action_confirm()
        self.assertTrue(order.can_invoice)
        action = order.action_create_invoice()
        self.assertEqual(action['context']['active_ids'], estimate.ids)
        invoice = estimate._create_invoices()
        self.assertEqual(invoice._get_myndaris_workshop_orders(), order)
        self.assertEqual(order.invoice_count, 1)
        html = str(self.env['ir.actions.report']._render_qweb_html(
            'account.report_invoice', invoice.ids)[0], 'utf-8')
        self.assertIn("4321 DDD", html)
        self.assertIn("Rear tyres worn", html)
