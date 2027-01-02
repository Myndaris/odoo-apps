from contextlib import suppress
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import HttpCase, tagged

from odoo.addons.myndaris_order_tracking.models import tracking_attempt

from .common import TrackingData


@tagged('post_install', '-at_install')
class TestTrackingSearch(TrackingData, HttpCase):
    """ The searches are counted in another transaction, that HttpCase undoes too at the end. """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.set_up_tracking()

    def find(self, number=None, proof='alba@example.com', visitor='81.0.0.1'):
        return self.env['sale.order']._find_myndaris_tracked_order(
            self.website.sudo(), number or self.order.name, proof, visitor)

    def test_email_and_postcode(self):
        for proof in ('alba@example.com', ' ALBA@example.com ', '08001', '08-001', '08 001'):
            with self.subTest(proof=proof):
                self.assertEqual(self.find(proof=proof.strip()), (self.order, False))
        self.assertEqual(self.find(number=f"#{self.order.name.lower()}"), (self.order, False))
        for proof in ('other@example.com', '08002', '0800', '+34600111222', '%', '--', 'Alba'):
            with self.subTest(proof=proof):
                self.assertFalse(self.find(proof=proof)[0])

    def test_wildcards_do_not_find_orders(self):
        for number in ('%', 'S%', '_' * len(self.order.name), ''):
            with self.subTest(number=number):
                self.assertFalse(self.find(number=number or ' ')[0])

    def test_accepted_data(self):
        self.website.myndaris_tracking_identify = 'email'
        self.assertFalse(self.find(proof='08001')[0])
        self.assertTrue(self.find()[0])
        self.website.myndaris_tracking_identify = 'postcode'
        self.assertFalse(self.find()[0])
        self.assertTrue(self.find(proof='08001')[0])

    def test_email_of_the_shop_is_not_a_proof(self):
        self.partner.email = 'hello@shop.example.com'
        self.assertFalse(self.find(proof='hello@shop.example.com')[0])

    def test_collection_point_is_not_a_proof(self):
        """ The address of the shop is public: its postcode does not identify a customer. """
        shop = self.env['res.partner'].create({
            'name': "Our shop", 'zip': "46001", 'parent_id': self.partner.id, 'type': 'delivery'})
        self.order.partner_shipping_id = shop
        self.assertTrue(self.find(proof='46001')[0])
        self.order.carrier_id = self.env['delivery.carrier'].create({
            'name': "Collect it", 'product_id': self.service.id, 'myndaris_tracking_pickup': True})
        self.assertFalse(self.find(proof='46001')[0])
        self.assertTrue(self.find(proof='08001')[0])

    def test_orders_that_are_not_shown(self):
        draft = self.make_order(confirm=False)
        self.assertFalse(self.find(number=draft.name)[0])
        draft.action_quotation_sent()
        self.assertTrue(self.find(number=draft.name)[0], "An online order waiting for the payment")

        quotation = self.make_order(confirm=False, website_id=False)
        quotation.action_quotation_sent()
        self.assertFalse(self.find(number=quotation.name)[0], "A quotation of the team is not an order yet")
        quotation.action_confirm()
        self.assertTrue(self.find(number=quotation.name)[0])
        self.website.myndaris_tracking_all_orders = False
        self.assertFalse(self.find(number=quotation.name)[0])
        self.assertTrue(self.find()[0])

        other = self.env['website'].create({'name': "Other website", 'company_id': self.company.id})
        self.order.website_id = other
        self.assertFalse(self.find()[0])

    def test_old_orders(self):
        long_ago = fields.Datetime.now() - timedelta(days=100)
        self.order.write({
            'date_order': long_ago, 'myndaris_tracking_received': long_ago, 'myndaris_tracking_confirmed': long_ago})
        self.env.flush_all()
        self.env.cr.execute("UPDATE sale_order SET create_date = %s WHERE id = %s", (long_ago, self.order.id))
        self.order.invalidate_recordset()
        self.assertFalse(self.find()[0])
        self.assertFalse(self.order.myndaris_tracking_url)
        self.website.myndaris_tracking_max_days = 120
        self.assertTrue(self.find()[0])
        self.website.myndaris_tracking_max_days = 30
        self.order.myndaris_tracking_note = "Waiting for the manufacturer"
        self.assertTrue(self.find()[0], "The days count from the last change")

    def test_limit_by_visitor(self):
        for number in range(tracking_attempt.MAX_BY_VISITOR_HOUR):
            self.assertEqual(self.find(number=f"NONE{number}"), (self.order.browse(), False))
        self.assertEqual(self.find(), (self.order.browse(), 'visitor'))
        self.assertEqual(self.find(visitor='81.0.0.2')[0], self.order, "Other visitors are not affected")

        later = self.env['myndaris.tracking.attempt']._get_hour() + 1
        with patch.object(self.env.registry['myndaris.tracking.attempt'], '_get_hour', return_value=later):
            self.assertEqual(self.find()[0], self.order)

    def test_found_orders_do_not_spend_the_limit(self):
        for _number in range(tracking_attempt.MAX_BY_VISITOR_HOUR + 2):
            self.assertEqual(self.find()[0], self.order)

    def test_limit_by_order(self):
        """ The postcodes of an order cannot be guessed from many connections, and its customer still gets in. """
        for number in range(tracking_attempt.MAX_POSTCODES_BY_ORDER_DAY):
            self.assertFalse(self.find(proof=f"0900{number}", visitor=f"81.0.1.{number}")[0])
        self.assertEqual(self.find(proof='08001', visitor='81.0.2.1'), (self.order.browse(), 'order'))
        self.assertEqual(self.find(visitor='81.0.2.2')[0], self.order)
        # A number that does not exist behaves in the same way.
        for number in range(tracking_attempt.MAX_POSTCODES_BY_ORDER_DAY):
            self.find(number='NONE1', proof=f"0900{number}", visitor=f"81.0.3.{number}")
        self.assertEqual(self.find(number='NONE1', proof='08001', visitor='81.0.4.1')[1], 'order')

    def test_limit_by_email(self):
        """ Who knows an email cannot try order numbers from many connections until finding its orders. """
        for proof, name in (('alba@example.com', self.order.name), ('nobody@example.com', 'NONE')):
            with self.subTest(proof=proof):
                for number in range(tracking_attempt.MAX_BY_EMAIL_DAY):
                    self.assertEqual(
                        self.find(number=f"NONE{number}", proof=proof, visitor=f"2a00:{number + 1:x}::1"),
                        (self.order.browse(), False))
                self.assertEqual(
                    self.find(number=name, proof=proof.upper(), visitor='2a00:ffff::1'), (self.order.browse(), 'email'))
        self.assertEqual(self.find(proof='08001', visitor='2a00:ffff::1')[0], self.order)
        self.assertTrue(self.order.myndaris_tracking_url, "The private link still works")

    def test_limit_by_block_of_networks(self):
        """ One person can have thousands of IPv6 networks. """
        limit = tracking_attempt.MAX_BY_VISITOR_HOUR * tracking_attempt.BLOCK_FACTOR
        for number in range(limit):
            self.find(number=f"NONE{number}", proof=f"a{number}@example.com", visitor=f"2a00:1:1:{number:x}::1")
        self.assertEqual(self.find(visitor='2a00:1:1:ffff::1')[1], 'visitor')
        self.assertEqual(self.find(visitor='2a00:1:2::1')[0], self.order)

    def test_the_count_stays_if_the_search_fails(self):
        with patch.object(self.env.registry['sale.order'], '_is_myndaris_tracking_proof', side_effect=ValueError):
            for _number in range(tracking_attempt.MAX_BY_VISITOR_HOUR):
                with suppress(ValueError):
                    self.find()
        self.assertEqual(self.find()[1], 'visitor')

    def test_attempts_do_not_store_personal_data(self):
        Attempt = self.env['myndaris.tracking.attempt']
        Attempt.search([]).unlink()
        self.find(number='NONE', proof='08001')
        keys = Attempt.search([]).mapped('key')
        self.assertEqual(len(keys), 2)
        self.assertTrue(all(len(key) == 64 and '81.0' not in key and 'NONE' not in key for key in keys))
        later = Attempt._get_hour() + 30
        with patch.object(self.env.registry['myndaris.tracking.attempt'], '_get_hour', return_value=later):
            Attempt._gc_attempts()
        Attempt.invalidate_model()
        self.assertFalse(Attempt.search([('key', 'in', keys)]))

    def test_networks(self):
        get_networks = self.env['myndaris.tracking.attempt']._get_networks
        home, block = get_networks('2a00:1:1:2::1')
        self.assertEqual([home, block], get_networks('2a00:1:1:2:aaaa::9'))
        self.assertNotEqual(home, get_networks('2a00:1:1:3::1')[0])
        self.assertEqual(block, get_networks('2a00:1:1:3::1')[1])
        self.assertEqual(get_networks('::ffff:81.0.0.1'), get_networks('81.0.0.1'))
        # The address of a proxy is that of many visitors.
        for address in ('unknown', '172.18.0.1', 'fd00::1'):
            self.assertEqual([factor for _network, factor in get_networks(address)], [tracking_attempt.PROXY_FACTOR])
