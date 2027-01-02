from odoo.exceptions import UserError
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

    def test_button_can_be_read(self):
        """ The first color of the emails is the one of their header, not the one of the text of a button. """
        self.order.company_id.write({'email_primary_color': '#000000', 'email_secondary_color': '#123456'})
        for template in (self.order._get_confirmation_template(), self.env.ref('myndaris_order_tracking.mail_template_news')):
            self.assertIn('background-color: #123456; color: #FFFFFF;', self.render(template))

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
