from odoo.exceptions import AccessError
from odoo.tests import tagged
from odoo.tests.common import new_test_user

from .common import TrackingCase


@tagged('post_install', '-at_install')
class TestTrackingAccess(TrackingCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.salesman, cls.manager, cls.employee = (
            new_test_user(cls.env, login=f'tracking_{name}', groups=groups, company_id=cls.company.id)
            for name, groups in (
                ('salesman', 'sales_team.group_sale_salesman'),
                ('manager', 'sales_team.group_sale_manager'),
                ('employee', 'base.group_user'),
            ))

    def test_salesperson(self):
        self.order.user_id = self.salesman
        order = self.order.with_user(self.salesman)
        order.myndaris_tracking_note = "Waiting for the manufacturer"
        order.action_myndaris_tracking_next()
        self.assertTrue(order.myndaris_tracking_step_id and order.myndaris_tracking_url)
        with self.assertRaises(AccessError):
            self.step('shipped').with_user(self.salesman).name = "Gone"

        self.order.user_id = self.manager
        event = self.order.myndaris_tracking_event_ids.with_user(self.salesman)
        event.invalidate_recordset()
        with self.assertRaises(AccessError):
            event.date = '2026-01-01 10:00:00'

    def test_manager(self):
        self.step('shipped').with_user(self.manager).name = "It left"
        self.assertIn("It left", dict(self.get_steps()))

    def test_nobody_else(self):
        public = self.website.user_id
        self.order._mark_myndaris_tracking_step(self.step('shipped'))
        for user in (self.employee, public):
            with self.subTest(user=user.login):
                self.assertFalse(self.env['myndaris.tracking.event'].with_user(user).has_access('read'))
                self.assertFalse(self.env['myndaris.tracking.step'].with_user(user).has_access('read'))
                self.assertFalse(self.env['myndaris.tracking.attempt'].with_user(user).has_access('read'))
                self.assertFalse(self.env['myndaris.tracking.shipment'].with_user(user).has_access('read'))
                with self.assertRaises(AccessError):
                    self.order.with_user(user).read(['myndaris_tracking_url'])

    def test_shipments_of_others(self):
        self.order.user_id = self.salesman
        shipment = self.env['myndaris.tracking.shipment'].with_user(self.salesman).create({
            'order_id': self.order.id, 'parcel_number': "AB123"})
        self.order.user_id = self.manager
        shipment.invalidate_recordset()
        with self.assertRaises(AccessError):
            shipment.parcel_number = "CD456"

    def test_invoicing(self):
        """ The people of other departments can open the orders, without the tab of the tracking page. """
        invoicing = new_test_user(
            self.env, login='tracking_invoicing', groups='account.group_account_invoice', company_id=self.company.id)
        for user, is_shown in ((self.salesman, True), (invoicing, False)):
            with self.subTest(user=user.login):
                arch = self.env['sale.order'].with_user(user).get_view(
                    self.env.ref('sale.view_order_form').id, 'form')['arch']
                self.assertEqual('name="myndaris_tracking_event_ids"' in arch, is_shown)

    def test_updates_are_private(self):
        update = self.env['myndaris.tracking.update'].with_user(self.manager).create({
            'order_ids': self.order.ids, 'note': "Private draft"})
        with self.assertRaises(AccessError):
            update.with_user(self.salesman).read(['note'])
