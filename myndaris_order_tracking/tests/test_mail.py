from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from .common import TrackingCase


@tagged('post_install', '-at_install')
class TestTrackingMail(TrackingCase):

    def get_news(self, order=None):
        return (order or self.order).message_ids.filtered(lambda message: "News about your order" in (message.subject or ''))

    def render(self, template, order=None):
        order = order or self.order
        return template._generate_template(order.ids, ['body_html', 'subject'])[order.id]['body_html']

    def test_button_in_the_confirmation(self):
        template = self.order._get_confirmation_template()
        self.assertIn(self.order.myndaris_tracking_url, self.render(template))
        self.website.myndaris_tracking_mail_button = False
        self.assertNotIn('/track-order/', self.render(template))
        self.website.myndaris_tracking_mail_button = True
        draft = self.make_order(confirm=False)
        self.assertNotIn('/track-order/', self.render(template, draft))
        other = template.copy({'name': "Other email"})
        self.assertNotIn('/track-order/', self.render(other))

    def test_button_in_the_email_sent(self):
        before = self.order.message_ids
        self.order._send_order_confirmation_mail()
        message = self.order.message_ids - before
        self.assertEqual(len(message), 1)
        self.assertEqual(message.body.count(self.order.myndaris_tracking_url), 1)

    def test_button_is_not_repeated(self):
        template = self.order._get_confirmation_template()
        template.body_html = '<p>Hello <a t-att-href="object.myndaris_tracking_url">here</a></p>'
        self.assertEqual(self.render(template).count('/track-order/'), 1)

    def test_note_by_email(self):
        self.order.myndaris_tracking_note = "First note"
        self.assertTrue(self.order.myndaris_tracking_note_date)
        self.assertFalse(self.get_news(), "Off by default")
        self.website.myndaris_tracking_note_mail = True
        self.order.myndaris_tracking_note = "First note "
        self.assertFalse(self.get_news(), "The same text is not news")
        self.order.myndaris_tracking_note = "Waiting for the manufacturer, <b>5 days</b>"
        news = self.get_news()
        self.assertEqual(len(news), 1)
        self.assertEqual(news.partner_ids, self.partner)
        self.assertIn("&lt;b&gt;5 days", news.body)
        self.assertIn(self.order.myndaris_tracking_url, news.body)
        self.order.myndaris_tracking_note = False
        self.assertEqual(len(self.get_news()), 1)
        self.assertFalse(self.order.myndaris_tracking_note_date)

    def test_email_says_the_same_as_the_page(self):
        template = self.env.ref('myndaris_order_tracking.mail_template_news')
        self.assertIn(self.get_tracking()['title'], self.render(template))
        if 'picking_ids' not in self.order._fields:
            self.order.order_line[0].qty_delivered = 1
            self.assertIn("Partly on its way", self.render(template))
        self.order._action_cancel()
        self.assertIn("This order has been cancelled", self.render(template))

    def test_customer_without_email(self):
        self.partner.email = False
        with self.assertRaises(UserError):
            self.order.action_send_myndaris_tracking_news()

    def test_several_orders(self):
        self.website.myndaris_tracking_note_mail = True
        draft = self.make_order(confirm=False)
        orders = self.order | self.make_order()
        wizard = self.env['myndaris.tracking.update'].with_context(
            active_model='sale.order', active_ids=(orders | draft).ids).create({
                'step_id': self.step('shipped').id, 'note': "It left this morning"})
        self.assertEqual(wizard.order_ids, orders)
        wizard.action_apply()
        for order in orders:
            self.assertEqual(order.myndaris_tracking_step_id, self.step('shipped'))
            self.assertEqual(order.myndaris_tracking_note, "It left this morning")
            self.assertEqual(len(self.get_news(order)), 1, "Only one email with everything")
        with self.assertRaises(UserError):
            self.env['myndaris.tracking.update'].create({'order_ids': orders.ids}).action_apply()

    def test_several_orders_of_different_kinds(self):
        """ Each order only gets the steps that it has. """
        collected = self.make_order(carrier_id=self.env['delivery.carrier'].create({
            'name': "Collect it", 'product_id': self.service.id, 'myndaris_tracking_pickup': True}).id)
        service = self.make_order([(self.service, 1)])
        orders = self.order | collected | service
        other = self.env['website'].create({'name': "Other website", 'company_id': self.company.id})
        foreign = self.env['myndaris.tracking.step'].create({'name': "Not mine", 'website_id': other.id})

        def update(step):
            return self.env['myndaris.tracking.update'].create({
                'order_ids': orders.ids, 'step_id': step.id, 'send_mail': True}).action_apply()['params']

        result = update(foreign)
        self.assertFalse(orders.myndaris_tracking_event_ids)
        self.assertEqual(result['type'], 'warning')
        self.assertIn("Orders updated: 0.", result['message'])
        self.assertFalse(self.get_news(orders), "Without changes there is no news")
        result = update(self.step('shipped'))
        self.assertEqual(orders.myndaris_tracking_event_ids.order_id, self.order)
        self.assertIn("Orders updated: 1. Emails: 1. Orders left in their step", result['message'])
        self.assertEqual(update(self.step('delivered'))['type'], 'success')
        self.assertEqual(
            [order.myndaris_tracking_step_id for order in orders],
            [self.step('delivered'), self.step('collected'), self.step('completed')])

    def test_steps_say_where_they_are_used(self):
        step = self.step('delivered')
        self.assertEqual(step.display_name, "Delivered")
        self.assertEqual(
            step.with_context(myndaris_tracking_where=True).display_name, "Delivered (Orders that are shipped)")

    def ship(self, number, *quantities):
        """ Send products with the delivery note of the order, without the Inventory app. """
        action = self.order.action_open_delivery_note_wizard()
        note = self.env['delivery.note.wizard'].with_context(**action['context']).create({'tracking_ref': number})
        for line, quantity in zip(note.note_line_ids, quantities, strict=True):
            line.product_uom_qty = quantity
        note.action_confirm()

    def test_delivery_notes(self):
        """ Each delivery note is a shipment, with its products and its parcel. """
        if 'picking_ids' in self.order._fields:
            self.skipTest("The Inventory app makes the shipments.")

        def get_shipments():
            return [(
                item['label'], bool(item['date']), item['parcels'],
                [(line['name'], line['quantity'], line['situation']) for line in item['lines']],
            ) for item in self.get_tracking()['shipments']]

        def parcel(number):
            return [{'number': number, 'url': f"https://courier.example.com/{number}"}]

        self.order.carrier_id = self.env['delivery.carrier'].create({
            'name': "Courier", 'product_id': self.service.id,
            'tracking_url': "https://courier.example.com/<shipmenttrackingnumber>"})
        self.ship("FIRST1", 1, 0)
        mail = self.order.message_ids.filtered(lambda message: "has been shipped" in (message.body or ''))
        self.assertIn(self.order.myndaris_tracking_url, mail.body)
        tracking = self.get_tracking()
        self.assertEqual(tracking['title'], "Partly on its way")
        self.assertTrue(next(step['date'] for step in tracking['steps'] if step['state'] == 'current'))
        first = ("On its way", True, parcel("FIRST1"), [("Oak Chair", "1", "")])
        self.assertEqual(get_shipments(), [
            first, ("Pending", False, [], [("Oak Chair", "2", "Sent so far: 1"), ("Desk Lamp", "1", "")])])

        self.ship("SECOND2", 1, 0)
        second = ("On its way", True, parcel("SECOND2"), [("Oak Chair", "1", "")])
        self.assertEqual(get_shipments(), [first, second, ("Pending", False, [], [("Desk Lamp", "1", "")])])

        # The rest is written by hand in the order.
        self.order.order_line.filtered(lambda line: line.product_id == self.lamp).qty_delivered = 1
        self.assertEqual(get_shipments(), [("On its way", False, [], [("Desk Lamp", "1", "")]), first, second])
        self.assertEqual(self.get_tracking()['title'], "On its way")
        self.assertEqual(self.get_tracking(delivery_means='delivered')['shipments'][1]['label'], "Delivered")
        self.assertEqual(self.order.myndaris_tracking_shipment_ids.mapped('products'), ["[CH-1] Oak Chair × 1"] * 2)

    def test_date_of_the_shipments(self):
        """ The step has the date of the first shipment, and the time to arrive counts from the last one. """
        if 'picking_ids' in self.order._fields:
            self.skipTest("The Inventory app makes the shipments.")
        self.ship("FIRST1", 2, 0)
        self.ship(False, 0, 1)
        first, second = self.order.myndaris_tracking_shipment_ids
        today = fields.Date.context_today(self.order)
        first.date = today - timedelta(days=10)
        second.date = today - timedelta(days=5)
        tracking = self.get_tracking()
        step = next(step for step in tracking['steps'] if step['state'] == 'current')
        self.assertEqual((step['name'], step['date_value']), ("On its way", first.date))
        self.assertFalse(tracking['notices'])
        second.date = first.date
        self.assertEqual(len(self.get_tracking()['notices']), 1)
        with self.assertRaises(ValidationError):
            first.parcel_link = "javascript:alert(1)"
