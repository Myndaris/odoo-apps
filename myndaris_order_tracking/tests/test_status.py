from datetime import datetime, time, timedelta

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import TrackingCase


@tagged('post_install', '-at_install')
class TestTrackingStatus(TrackingCase):

    def deliver(self, order, *quantities):
        """ Write the quantities delivered as the team does without the Inventory app. """
        if 'picking_ids' in order._fields:
            self.skipTest("With the Inventory app the quantities come from the transfers.")
        for line, quantity in zip(order.order_line, quantities):
            line.qty_delivered = quantity

    def test_order_without_account_steps(self):
        order = self.make_order(confirm=False)
        order.action_quotation_sent()
        self.assertEqual(self.get_steps(order)[:2], [("Order received", 'current'), ("Confirmed", 'next')])
        order.action_confirm()
        self.assertTrue(order.myndaris_tracking_received and order.myndaris_tracking_confirmed)
        self.assertEqual(
            [name for name, _state in self.get_steps(order)],
            ["Order received", "Confirmed", "In preparation", "On its way", "Delivered"])
        self.assertIn(("Order received", 'done'), self.get_steps(order))

    def test_marked_by_hand(self):
        self.step('confirmed').message = "All good"
        self.order._mark_myndaris_tracking_step(self.step('shipped'), fields.Datetime.now() - timedelta(days=1))
        tracking = self.get_tracking()
        self.assertEqual(tracking['title'], "On its way")
        self.assertEqual(
            [step['state'] for step in tracking['steps']], ['done', 'done', 'done', 'current', 'next'])
        self.assertTrue(tracking['steps'][3]['date'])
        self.assertEqual(self.order.myndaris_tracking_next_step_id, self.step('delivered'))
        self.order.action_myndaris_tracking_next()
        self.assertEqual(self.order.myndaris_tracking_step_id, self.step('delivered'))
        self.assertFalse(self.order.myndaris_tracking_next_step_id)
        with self.assertRaises(UserError):
            self.order.action_myndaris_tracking_next()
        # Marking it again only changes the date.
        self.order._mark_myndaris_tracking_step(self.step('delivered'))
        self.assertEqual(len(self.order.myndaris_tracking_event_ids), 2)
        self.order.myndaris_tracking_event_ids.unlink()
        self.assertNotEqual(self.get_tracking()['title'], "Delivered")

    def test_own_steps(self):
        engraving = self.env['myndaris.tracking.step'].create({'name': "Engraving", 'message': "By hand"})
        self.assertNotIn("Engraving", dict(self.get_steps()), "Only in the orders that have it")
        self.order._mark_myndaris_tracking_step(engraving)
        self.assertEqual(dict(self.get_steps())["Engraving"], 'current')
        self.assertEqual(self.get_tracking()['message'], "By hand")
        engraving.show_before = True
        self.assertEqual(dict(self.get_steps(self.make_order()))["Engraving"], 'next')
        with self.assertRaises(UserError):
            engraving.unlink()
        engraving.active = False
        self.assertIn("Engraving", dict(self.get_steps()))
        self.assertNotIn("Engraving", dict(self.get_steps(self.make_order())))

    def test_step_that_nobody_marked(self):
        """ The page never says that something has been done if the team has not said it. """
        engraving = self.env['myndaris.tracking.step'].create({'name': "Engraving", 'show_before': True})
        self.assertEqual(dict(self.get_steps())["Engraving"], 'next')
        self.order._mark_myndaris_tracking_step(self.step('shipped'))
        self.assertNotIn("Engraving", dict(self.get_steps()))
        self.order._mark_myndaris_tracking_step(engraving)
        self.assertEqual(dict(self.get_steps())["Engraving"], 'done')
        self.assertEqual(self.get_tracking()['title'], "On its way")

    def test_confirmed_again(self):
        """ An order that goes back to quotation loses what the team had marked. """
        self.order._mark_myndaris_tracking_step(self.step('delivered'))
        self.order.write({
            'myndaris_tracking_ref': "AB123", 'myndaris_tracking_link': "https://courier.example.com/AB123"})
        self.order._action_cancel()
        self.assertTrue(self.order.myndaris_tracking_event_ids)
        self.order.action_draft()
        self.assertFalse(
            self.order.myndaris_tracking_event_ids or self.order.myndaris_tracking_ref
            or self.order.myndaris_tracking_link)
        self.order.action_confirm()
        self.assertNotEqual(self.get_tracking()['title'], "Delivered")

    def test_steps_by_website(self):
        other = self.env['website'].create({'name': "Other website", 'company_id': self.company.id})
        self.env['myndaris.tracking.step'].create([
            {'name': "Mine", 'show_before': True, 'website_id': self.website.id},
            {'name': "Not mine", 'show_before': True, 'website_id': other.id}])
        names = dict(self.get_steps())
        self.assertIn("Mine", names)
        self.assertNotIn("Not mine", names)

    def test_collected_in_the_shop(self):
        self.order.carrier_id = self.env['delivery.carrier'].create({
            'name': "Collect it", 'product_id': self.service.id, 'myndaris_tracking_pickup': True})
        names = [name for name, _state in self.get_steps()]
        self.assertEqual(names[-2:], ["Ready to collect", "Collected"])
        self.order._mark_myndaris_tracking_step(self.step('ready'))
        self.assertEqual(self.get_tracking()['title'], "Ready to collect")

    def test_only_services(self):
        order = self.make_order([(self.service, 1)])
        self.assertEqual([name for name, _state in self.get_steps(order)], ["Order received", "Confirmed", "Completed"])
        self.assertEqual(self.get_tracking(order)['shipments'][0]['lines'][0]['name'], "Assembly")
        order = self.make_order([(self.service, 4)])
        order.order_line.qty_delivered = 1
        tracking = self.get_tracking(order)
        self.assertEqual(tracking['title'], "Confirmed", "A service does not travel")
        self.assertIn("is done", tracking['message'])
        self.assertEqual(tracking['shipments'][0]['lines'][0]['situation'], "Delivered so far: 1")

    def test_quantities_without_inventory(self):
        self.deliver(self.order, 1, 0)
        tracking = self.get_tracking()
        self.assertEqual(tracking['title'], "Partly on its way")
        self.assertEqual(
            [line['situation'] for line in tracking['shipments'][0]['lines']], ["Sent so far: 1", "Still to come"])
        self.deliver(self.order, 2, 1)
        self.assertEqual(self.get_tracking()['title'], "On its way")
        self.assertEqual(self.get_tracking(delivery_means='delivered')['title'], "Delivered")
        self.deliver(self.order, 1, 0)
        self.assertEqual(self.get_tracking()['title'], "Partly delivered")

    def test_cancelled(self):
        self.order._action_cancel()
        tracking = self.get_tracking()
        self.assertEqual((tracking['status'], tracking['steps'], tracking['shipments']), ('cancelled', [], []))
        self.assertTrue(self.order._is_myndaris_tracking_open(self.website))

    def test_expected_date(self):
        today = fields.Date.context_today(self.order)
        self.assertFalse(self.get_tracking()['expected'], "Nothing is invented")
        self.order.commitment_date = fields.Datetime.now() + timedelta(days=5)
        promised = self.get_tracking()['expected']
        self.assertTrue(promised)
        self.order.myndaris_tracking_date = today + timedelta(days=9)
        self.assertNotEqual(self.get_tracking()['expected'], promised)
        self.order.myndaris_tracking_date = today - timedelta(days=2)
        tracking = self.get_tracking()
        self.assertFalse(tracking['expected'])
        self.assertIn("taking longer", tracking['notices'][0])
        self.order._mark_myndaris_tracking_step(self.step('delivered'))
        self.assertFalse(self.get_tracking()['notices'])

    def test_promised_day_after_it_left(self):
        """ Odoo does not know when a parcel arrives: an order that has left is never announced as late. """
        now = fields.Datetime.now()
        today = fields.Date.context_today(self.order)
        self.order._mark_myndaris_tracking_step(self.step('shipped'), now - timedelta(days=9))
        for days_ago, notices in ((-1, 0), (1, 0), (2, 0), (3, 1)):
            with self.subTest(days_ago=days_ago):
                self.order.myndaris_tracking_date = today - timedelta(days=days_ago)
                tracking = self.get_tracking()
                self.assertEqual(bool(tracking['expected']), days_ago < 0)
                self.assertEqual(len(tracking['notices']), notices)
        self.assertIn("If you do not have it yet", tracking['notices'][0])
        # It left yesterday, after the promised day.
        self.order._mark_myndaris_tracking_step(self.step('shipped'), now - timedelta(days=1))
        self.assertFalse(self.get_tracking()['notices'])
        # A step of the shop after that one does not change it, nor one after the delivery.
        customs = self.env['myndaris.tracking.step'].create({'name': "At customs", 'sequence': 55})
        self.order._mark_myndaris_tracking_step(customs)
        self.assertEqual((self.get_tracking()['title'], self.get_tracking()['notices']), ("At customs", []))

    def test_promised_day_in_other_time_zones(self):
        day = fields.Date.context_today(self.order) + timedelta(days=5)
        self.order.commitment_date = datetime.combine(day, time.min)
        for timezone in ('UTC', 'America/New_York', 'Asia/Tokyo'):
            with self.subTest(timezone=timezone):
                order = self.order.with_context(tz=timezone)
                self.assertEqual(order._get_myndaris_tracking_expected_day(), day, "A day without a time")
        self.order.commitment_date = datetime.combine(day, time(1, 30))
        order = self.order.with_context(tz='America/New_York')
        self.assertEqual(order._get_myndaris_tracking_expected_day(), day - timedelta(days=1))

    def test_ready_to_collect_is_not_late(self):
        self.order.write({
            'carrier_id': self.env['delivery.carrier'].create({
                'name': "Collect it", 'product_id': self.service.id, 'myndaris_tracking_pickup': True}).id,
            'myndaris_tracking_date': fields.Date.context_today(self.order) - timedelta(days=3),
        })
        self.assertIn("taking longer", self.get_tracking()['notices'][0])
        self.order._mark_myndaris_tracking_step(self.step('ready'))
        self.assertFalse(self.get_tracking()['notices'])

    def test_long_time_on_its_way(self):
        self.order._mark_myndaris_tracking_step(self.step('shipped'), fields.Datetime.now() - timedelta(days=8))
        self.assertIn("should have arrived", self.get_tracking()['notices'][0])
        self.assertFalse(self.get_tracking(arrival_days=0)['notices'])

    def test_parcel_written_by_hand(self):
        self.order.carrier_id = self.env['delivery.carrier'].create({
            'name': "Courier", 'product_id': self.service.id,
            'tracking_url': "https://courier.example.com/?n=<shipmenttrackingnumber>"})
        self.order.myndaris_tracking_ref = "AB 123"
        parcel = self.get_tracking()['shipments'][0]['parcels'][0]
        self.assertEqual(parcel, {'number': "AB 123", 'url': ''}, "A link with spaces is not valid")
        self.order.myndaris_tracking_ref = "AB123"
        self.assertEqual(
            self.get_tracking()['shipments'][0]['parcels'][0]['url'], "https://courier.example.com/?n=AB123")
        self.order.myndaris_tracking_link = "https://other.example.com/AB123"
        self.assertEqual(
            self.get_tracking(show_products=False)['shipments'][0]['parcels'][0]['url'],
            "https://other.example.com/AB123")
        with self.assertRaises(ValidationError):
            self.order.myndaris_tracking_link = "javascript:alert(1)"

    def test_products(self):
        line = self.get_tracking()['shipments'][0]['lines'][0]
        self.assertEqual((line['name'], line['quantity']), ("Oak Chair", "2"))
        self.assertFalse(any(item['lines'] for item in self.get_tracking(show_products=False)['shipments']))

    def test_copy_starts_from_zero(self):
        self.order.write({'myndaris_tracking_note': "Something", 'myndaris_tracking_ref': "AB123"})
        self.order._mark_myndaris_tracking_step(self.step('shipped'))
        copy = self.order.copy()
        self.assertFalse(
            copy.myndaris_tracking_note or copy.myndaris_tracking_ref or copy.myndaris_tracking_event_ids
            or copy.myndaris_tracking_received)

    @mute_logger('odoo.sql_db')
    def test_settings_are_checked(self):
        for values in (
            {'myndaris_tracking_max_days': 0}, {'myndaris_tracking_arrival_days': -1},
            {'myndaris_tracking_contact_email': 'nobody'},
        ):
            with self.subTest(values=values), self.assertRaises(ValidationError):
                self.website.write(values)

    def test_menu_link(self):
        menus = self.env['website.menu'].search([
            ('website_id', '=', self.website.id), ('url', '=', '/track-order')])
        self.assertFalse(menus)
        self.website.myndaris_tracking_menu = True
        self.website.myndaris_tracking_menu = True
        menus = menus.search([('website_id', '=', self.website.id), ('url', '=', '/track-order')])
        self.assertEqual(len(menus), 1)
        self.assertTrue(menus.is_visible)
        self.website.myndaris_tracking_enabled = False
        menus.invalidate_recordset(['is_visible'])
        self.assertFalse(menus.is_visible)
        self.website.myndaris_tracking_menu = False
        self.assertFalse(menus.exists())
