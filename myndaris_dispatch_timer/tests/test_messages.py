from datetime import date, datetime, timedelta
from unittest.mock import patch

import pytz

from odoo.tests import Form, tagged

from odoo.addons.myndaris_dispatch_timer.tests.common import DispatchCommon

READY = {'kind': 'ship', 'days': 0}


@tagged('post_install', '-at_install')
class TestDispatchMessages(DispatchCommon):

    def test_text_of_each_situation(self):
        self._add_holiday('2027-01-06', name="Epiphany")
        for moment, text in (
            ('2027-01-04 11:46', "Order within 2 h 14 min and it ships today."),
            ('2027-01-04 18:00', "Order now and it ships tomorrow."),
            ('2027-01-09 18:00', "We do not ship today. Order now and it ships on Monday, January 11."),
            ('2027-01-06 10:00', "Today is a holiday for us. Order now and it ships tomorrow."),
        ):
            with self.subTest(moment=moment):
                self.assertIn(text, self._get_text(READY, moment))
        self.assertIn(
            "It needs some preparation: order now and it ships on Friday, January 8.",
            self._get_text({'kind': 'ship', 'days': 3}, '2027-01-04 10:00'))

    def test_arrival(self):
        self.assertIn(
            "Estimated arrival: Tuesday, January 5 – Wednesday, January 6.",
            self._get_text(READY, '2027-01-04 10:00'))
        self.timetable.write({'transit_max': 1, 'date_style': 'short'})
        self.assertIn("Estimated arrival: Tue, Jan 5.", self._get_text(READY, '2027-01-04 10:00'))

    def test_cutoff_time_instead_of_countdown(self):
        self.timetable.display_mode = 'time'
        text = self._get_text(READY, '2027-01-04 10:00', country=self.company.country_id)
        self.assertRegex(text, r"Order before 0?2:00\sPM and it ships today\.")
        abroad = self.spain if self.company.country_id != self.spain else self.portugal
        self.assertRegex(
            self._get_text(READY, '2027-01-04 10:00', country=abroad),
            r"Order before 0?2:00\sPM \(Madrid time\) and")

    def test_cutoff_time_at_the_end_of_the_day(self):
        self.timetable.display_mode = 'time'
        self.timetable.day_ids.cutoff = 24
        self.assertRegex(
            self._get_text(READY, '2027-01-04 10:00'), r"Order before 11:59\sPM and it ships today\.")

    def test_own_text_is_escaped(self):
        self.timetable.text_after = "<b>Late</b> {dispatch}, {holiday}{days}{arrival}"
        html = str(self.timetable._render_status(
            READY, now=self.timetable._from_local(date(2027, 1, 4), 18)))
        self.assertIn("&lt;b&gt;Late&lt;/b&gt;", html)
        self.assertIn("<strong>tomorrow</strong>", html)

    def test_countdown(self):
        format_countdown = self.timetable._format_countdown
        for delta, text in (
            (timedelta(seconds=20), "1 min"),
            (timedelta(hours=2), "2 h 0 min"),
            (timedelta(days=1, minutes=5, seconds=59), "1 d 0 h 5 min"),
        ):
            self.assertEqual(format_countdown(delta).replace('\xa0', ' '), text)
        self.timetable.show_seconds = True
        self.assertEqual(
            format_countdown(timedelta(minutes=5, seconds=9)).replace('\xa0', ' '), "5 min 9 s")

    def test_countdown_attributes(self):
        now = self.timetable._from_local(date(2027, 1, 4), 13)
        attributes = self.timetable._get_countdown_attributes(self.timetable._get_estimate(now=now))
        self.assertEqual(attributes['data-dt-cutoff'], 3600)
        self.assertEqual(attributes['data-dt-expiry'], 3601)
        self.assertEqual(
            attributes['data-dt-now'],
            int(pytz.utc.localize(datetime(2027, 1, 4, 12)).timestamp()))

    def test_languages(self):
        self.env['res.lang']._activate_lang('fr_FR')
        timetable = self.timetable.with_context(lang='fr_FR')
        self.assertEqual(timetable._format_date(date(2027, 1, 5)), "mardi 5 janvier")
        timetable.text_before = "Commandez sous {countdown}"
        html = str(timetable._render_status(
            READY, now=timetable._from_local(date(2027, 1, 4), 12)))
        self.assertIn("Commandez sous", html)
        self.assertIn("mardi 5 janvier", html)

    def test_rule_of_product_and_categories(self):
        parent = self.env['product.category'].create({'name': "Furniture"})
        child = self.env['product.category'].create({'name': "Tables", 'parent_id': parent.id})
        self.template.categ_id = child
        self.timetable.preparation_days = 1
        get_status = self.template._myndaris_dt_get_status
        self.assertEqual(get_status(self.timetable), {'kind': 'ship', 'days': 1})
        parent.write({'myndaris_dt_mode': 'days', 'myndaris_dt_days': 5})
        self.assertEqual(get_status(self.timetable), {'kind': 'ship', 'days': 5})
        child.write({'myndaris_dt_mode': 'text', 'myndaris_dt_text': "Made for you"})
        self.assertEqual(get_status(self.timetable), {'kind': 'text', 'text': "Made for you"})
        self.template.write({'myndaris_dt_mode': 'days', 'myndaris_dt_days': 0})
        self.assertEqual(get_status(self.timetable), {'kind': 'ship', 'days': 0})
        self.template.myndaris_dt_mode = 'none'
        self.assertEqual(get_status(self.timetable), {'kind': 'hidden'})

    def test_customer_lead_time(self):
        if not self.timetable.has_customer_lead:
            self.skipTest("There is no customer lead time without Inventory")
        self.template.with_company(self.company).sale_delay = 4
        self.assertEqual(self.template._myndaris_dt_get_status(self.timetable)['days'], 0)
        self.timetable.use_customer_lead = True
        self.assertEqual(self.template._myndaris_dt_get_status(self.timetable)['days'], 4)

    def test_services_and_shortages(self):
        render = self.timetable._render_status
        self.template.type = 'service'
        status = self.template._myndaris_dt_get_status(self.timetable)
        self.assertEqual(status, {'kind': 'service'})
        self.assertFalse(render(status))
        self.timetable.show_service = True
        self.assertIn("nothing to ship", render(status))
        self.template.type = 'consu'
        status = self.template._myndaris_dt_get_status(self.timetable, 'backorder')
        self.assertIn("On back order", render(status))
        self.timetable.backorder_days = 10
        self.assertEqual(
            self.template._myndaris_dt_get_status(self.timetable, 'backorder'),
            {'kind': 'ship', 'days': 10})
        status = self.template._myndaris_dt_get_status(self.timetable, 'out_of_stock')
        self.assertFalse(render(status))

    def test_stock(self):
        if 'allow_out_of_stock_order' not in self.template._fields:
            self.skipTest("Without Website Stock, products never run out")
        product = self.template.product_variant_id
        get_shortage = self.template._myndaris_dt_get_shortage
        self.assertEqual(get_shortage(product, self.website), '', "Its stock is not tracked")
        self.template.write({'is_storable': True, 'allow_out_of_stock_order': True})
        self.assertEqual(get_shortage(product, self.website), 'backorder')
        self.template.allow_out_of_stock_order = False
        self.assertEqual(get_shortage(product, self.website), 'out_of_stock')

    def test_stock_of_a_combo(self):
        if 'allow_out_of_stock_order' not in self.template._fields:
            self.skipTest("Without Website Stock, products never run out")
        other = self.template.copy({'name': "Green mug"})
        combo = self._create_combo(self.template | other)
        get_shortage = combo._myndaris_dt_get_shortage
        product = combo.product_variant_id
        self.template.write({'is_storable': True, 'allow_out_of_stock_order': False})
        self.assertEqual(get_shortage(product, self.website), '', "The other one can be chosen")
        other.write({'is_storable': True, 'allow_out_of_stock_order': True})
        self.assertEqual(get_shortage(product, self.website), 'backorder')
        other.allow_out_of_stock_order = False
        self.assertEqual(get_shortage(product, self.website), 'out_of_stock')
        self.assertNotIn("it ships", combo._myndaris_dt_render(self.website, product))

    def test_preparation_days_of_a_combo(self):
        slow = self.template.copy({
            'name': "Mug with your name", 'myndaris_dt_mode': 'days', 'myndaris_dt_days': 4})
        get_days = lambda combo: combo._myndaris_dt_get_status(self.timetable).get('days')
        self.assertEqual(get_days(self._create_combo(self.template | slow)), 0)
        combo = self._create_combo(self.template, slow)
        self.assertEqual(get_days(combo), 4, "It waits for the slowest product")
        combo.write({'myndaris_dt_mode': 'days', 'myndaris_dt_days': 6})
        self.assertEqual(get_days(combo), 6)
        slow.myndaris_dt_mode = 'none'
        self.assertEqual(combo._myndaris_dt_get_status(self.timetable), {'kind': 'hidden'})

    def test_shop_holiday_of_the_other_module(self):
        """`myndaris_shop_vacation` closes the shop, or delays the orders, between two dates."""
        now = self.timetable._from_local(date(2027, 1, 4), 10)
        vacation = {
            'mode': 'delayed', 'active': True, 'start': datetime(2027, 1, 2), 'back': date(2027, 1, 20)}
        with patch.object(
            type(self.website), '_myndaris_get_vacation', lambda website: vacation, create=True,
        ):
            estimate = self.timetable._get_estimate(now=now, website=self.website)
            self.assertEqual(estimate['situation'], 'holiday')
            self.assertEqual(estimate['dispatch'], date(2027, 1, 20))
            self.assertTrue(self.website._myndaris_dt_get_timetable())
            vacation['mode'] = 'closed'
            self.assertFalse(self.website._myndaris_dt_get_timetable())

    def test_preview(self):
        """What would a customer see on Friday at 18:00?"""
        preview = Form(self.env['myndaris.dispatch.preview'].with_context(
            default_timetable_id=self.timetable.id))
        preview.day = '2027-01-08'
        preview.hour = 18
        self.assertIn("on Monday, January 11", self._to_text(preview.message))
        self.assertIn("No dispatch on this weekday", preview.schedule)
        self.assertIn("Mon, Jan 11", preview.schedule)
        self.template.myndaris_dt_mode = 'none'
        preview.product_tmpl_id = self.template
        self.assertIn("Nothing is shown", preview.message)
