from odoo.exceptions import ValidationError
from odoo.fields import Command
from odoo.tests import TransactionCase, tagged

from odoo.addons.myndaris_made_to_measure.tests.common import MadeToMeasureMixin


@tagged('post_install', '-at_install')
class TestMadeToMeasurePrice(TransactionCase, MadeToMeasureMixin):
    _test_user_groups = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._create_mtm_products()

    def _get_price(self, product, width, height, extras=None):
        price = product._mtm_get_price(width, height, extras or self.env['myndaris.mtm.extra'])
        return price and round(price['total'], 4)

    def test_price_table(self):
        for width, height, price in (
            (40, 50, 80), (100, 100, 80), (100.1, 100, 100), (100, 100.1, 110), (150, 200, 140), (200, 100, 120),
            (200, 200, None),
        ):
            self.assertEqual(self._get_price(self.blind, width, height), price, (width, height))

    def test_price_per_area(self):
        self.assertEqual(self._get_price(self.glass, 100, 100), 15, "The minimum area is charged")
        self.assertEqual(self._get_price(self.glass, 1000, 700), 36.72, "Charged as 1020 x 720 mm")
        self.assertEqual(self._get_price(self.glass, 1020, 720), 36.72)
        self.glass.mtm_billing_step = 0
        self.assertEqual(self._get_price(self.glass, 1000, 700), 35)

    def test_price_per_length(self):
        self.assertEqual(self._get_price(self.rail, 0.5, 0), 12)
        self.assertEqual(self._get_price(self.rail, 2.35, 0), 28.2)

    def test_extras(self):
        self.assertEqual(self._get_price(self.blind, 120, 200, self.left + self.motor), 260)
        self.assertEqual(self._get_price(self.blind, 120, 200, self.guides), 160)
        self.assertEqual(self._get_price(self.blind, 120, 200, self.blackout), 154)
        extras = self.env['myndaris.mtm.extra'].create([
            {'name': kind, 'kind': kind, 'amount': 10, 'product_tmpl_id': self.glass.id}
            for kind in ('width', 'perimeter', 'area')
        ])
        self.glass.mtm_billing_step = 0
        for extra, amount in zip(extras, (10, 34, 7)):
            self.assertEqual(self._get_price(self.glass, 1000, 700, extra), 35 + amount, extra.name)
        extras[0].write({'kind': 'fixed', 'amount': -500})
        self.assertEqual(self._get_price(self.glass, 1000, 700, extras[0]), 0, "A price is never negative")

    def test_markup_and_rounding(self):
        self.blind.write({'mtm_markup': 15, 'mtm_price_rounding': 0.5})
        self.assertEqual(self._get_price(self.blind, 150, 100), 115)
        self.assertEqual(self._get_price(self.blind, 100, 200), 126.5)
        self.assertEqual(self._get_price(self.blind, 100, 200, self.motor), 246.5, "The markup is not for the extras")
        self.glass.write({'mtm_markup': 10, 'mtm_price_rounding': 1})
        self.assertEqual(self._get_price(self.glass, 1000, 700), 40)

    def test_limits(self):
        none = self.env['myndaris.mtm.extra']
        self.assertFalse(self.blind._mtm_get_errors(100, 100, self.left))
        self.assertEqual(self.blind._mtm_get_errors(39.9, 100, self.left)['width'], "It must be between 40 and 200 cm.")
        self.assertEqual(self.blind._mtm_get_errors(100, 200.1, self.left)['height'], "It cannot be more than 200 cm.")
        self.assertEqual(self.blind._mtm_get_errors(100, 0, self.left)['height'], "Enter this measure.")
        self.assertEqual(self.blind._mtm_get_errors(200, 200, self.left).keys(), {'size'})
        self.blind.mtm_max_width = 180
        self.assertIn("180", self.blind._mtm_get_errors(190, 100, self.left)['width'])
        self.assertFalse(self.rail._mtm_get_errors(2, 0, none), "The height is not asked by linear metre")

    def test_choices(self):
        none = self.env['myndaris.mtm.extra']
        for extras in (none, self.guides, self.left + self.motor):
            self.assertEqual(self.blind._mtm_get_errors(100, 100, extras), {'extras': "Choose one option: Control."})
        foreign = self.glass.mtm_extra_ids.create({'name': "Holes", 'product_tmpl_id': self.glass.id})
        self.assertIn('extras', self.blind._mtm_get_errors(100, 100, self.left + foreign))

    def test_sales_price_is_the_lowest(self):
        self.assertEqual(self.blind.list_price, 80)
        self.assertEqual(self.glass.list_price, 15)
        self.assertEqual(self.rail.list_price, 12)
        self.left.amount = 5
        self.assertEqual(self.blind.list_price, 85)
        self.blind.list_price = 3
        self.assertEqual(self.blind.list_price, 85)
        self.blind.mtm_min_width = 120
        self.assertEqual(self.blind.list_price, 105)
        self.glass.mtm_rate = 100
        self.assertEqual(self.glass.list_price, 30)

    def test_wrong_settings(self):
        for product, values in (
            (self.blind, {'mtm_table': False}),
            (self.blind, {'mtm_table': {'widths': [100, 90], 'heights': [100], 'prices': [[1, 2]]}}),
            (self.blind, {'mtm_table': {'widths': [100, 200], 'heights': [100], 'prices': [[1]]}}),
            (self.blind, {'mtm_table': {'widths': [100], 'heights': [100], 'prices': [[None]]}}),
            (self.blind, {'mtm_table': {'widths': [100], 'heights': [100], 'prices': [["1"]]}}),
            (self.blind, {'mtm_table': ["100"]}),
            (self.blind, {'mtm_min_width': 300}),
            (self.glass, {'mtm_rate': 0}),
            (self.glass, {'mtm_max_height': 0}),
            (self.glass, {'mtm_min_width': 3000}),
            (self.glass, {'mtm_billing_step': -1}),
            (self.rail, {'mtm_extra_ids': [Command.create({'name': "Hem", 'kind': 'area', 'amount': 1})]}),
        ):
            with self.subTest(values=values), self.assertRaises(ValidationError), self.cr.savepoint():
                product.write(values)

    def test_duplicate_product(self):
        copy = self.blind.copy()
        self.assertEqual(copy.mtm_extra_ids.mapped('name'), self.blind.mtm_extra_ids.mapped('name'))
        self.assertEqual(self._get_price(copy, 150, 100), 100)
