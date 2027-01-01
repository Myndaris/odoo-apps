from datetime import timedelta

from lxml import html

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from .common import FoodSafetyCommon


@tagged('post_install', '-at_install')
class TestFoodReport(FoodSafetyCommon):

    def _render(self, report_name, records):
        page = self.env['ir.actions.report']._render_qweb_html(report_name, records.ids)[0]
        return page.decode() if isinstance(page, bytes) else str(page)

    def test_month_report(self):
        reading = self._read(3.4, staff_id=self.staff.id)
        reading.write({'value': 3.7, 'correction_reason': "Read it again"})
        self._read(11.2, corrective_action="Moved the food to the freezer")
        self.env['myndaris.food.cleaning'].with_user(self.cook).create({'task_id': self.task.id})
        self.env['myndaris.food.reception'].with_user(self.cook).create({
            'product_name': "Chicken breasts", 'goods_type_id': self.goods_type.id, 'supplier_id': self.supplier.id,
            'site_id': self.site.id, 'packaging': 'ok', 'labelling': 'ok', 'temperature': 3, 'lot': "LOT-77"})
        now = self.site._get_working_day()
        report = self.env['myndaris.food.report'].with_user(self.cook).create({
            'site_id': self.site.id, 'month': str(now.month), 'year': str(now.year)})
        action = report.action_print()
        self.assertEqual(action['report_name'], 'myndaris_food_safety.report_food_month')
        page = self._render('myndaris_food_safety.report_food_month', report)
        for text in ("Test Bistro", "Test fridge", "3.7 °C", "11.2 °C", "AR", "Alex Romero", "Worktops", "Chicken breasts",
                     "LOT-77", "Green Farm", "Moved the food to the freezer", "Read it again"):
            self.assertIn(text, page)

    def test_report_of_another_month(self):
        self._read(3.4)
        today = self.site._get_working_day()
        previous = today.replace(day=1) - timedelta(days=1)
        report = self.env['myndaris.food.report'].create({
            'site_id': self.site.id, 'month': str(previous.month), 'year': str(previous.year)})
        data = report._get_report_data()
        self.assertEqual(data['summary'][0][1], 0)
        self.assertEqual(len(data['days']), previous.day)
        self.assertTrue(self._render('myndaris_food_safety.report_food_month', report))
        if today.month < 12:
            with self.assertRaises(ValidationError):
                report.write({'month': '12', 'year': str(today.year)})

    def test_missing_checks_are_printed(self):
        """One reading out of two, a cleaning that was not done, a closed date and an incident put aside."""
        first = (self.site._get_working_day().replace(day=1) - timedelta(days=1)).replace(day=1)
        noon = lambda day: fields.Datetime.to_datetime(first.replace(day=day)) + timedelta(hours=10)
        self._read(3, date=noon(2))
        self._read(3, date=noon(3))
        self._read(3, date=noon(3) + timedelta(hours=1))
        self.env['myndaris.food.cleaning'].create({'task_id': self.task.id, 'date': noon(3)})
        self.env['myndaris.food.closure'].create({'site_id': self.site.id, 'date_from': first.replace(day=4)})
        incident = self.env['myndaris.food.incident'].create({
            'name': "Written twice", 'site_id': self.site.id, 'date': noon(2)})
        incident.write({'is_void': True, 'correction_reason': "The same one"})
        report = self.env['myndaris.food.report'].create({
            'site_id': self.site.id, 'month': str(first.month), 'year': str(first.year)})
        data = report._get_report_data()
        self.assertEqual(
            [row['cells'][0]['missing'] for row in data['tables'][0]['rows'][:5]], [(0, 2), (1, 2), None, None, (0, 2)])
        self.assertEqual(
            [cell['missing'] for cell in data['areas'][0]['tasks'][0]['cells'][:5]], [(0, 1), (0, 1), None, None, (0, 1)])
        self.assertEqual(dict(data['summary'])["Incidents"], 0)
        page = self._render('myndaris_food_safety.report_food_month', report)
        for text in ("No record", "Written twice", "Registered by mistake", "Closed"):
            self.assertIn(text, page)

    def test_empty_data_keeps_its_column(self):
        self.env['myndaris.food.reception'].create({
            'product_name': "Flour", 'goods_type_id': self.goods_type.id, 'supplier_name': "The Mill",
            'site_id': self.site.id, 'packaging': 'ok', 'labelling': 'ok', 'temperature': 3})
        self.env['myndaris.food.incident'].create({'name': "Broken lamp", 'site_id': self.site.id})
        today = self.site._get_working_day()
        report = self.env['myndaris.food.report'].create({
            'site_id': self.site.id, 'month': str(today.month), 'year': str(today.year)})
        page = html.fromstring(self._render('myndaris_food_safety.report_food_month', report))
        for text, columns in (("Flour", 11), ("Broken lamp", 5)):
            row = page.xpath(f"//tr[td[contains(., '{text}')]]")[0]
            self.assertEqual(len(row.xpath("./td")), columns, text)

    def test_initials_are_different(self):
        initials = self.env['myndaris.food.report']._get_initials(["Ana Ruiz", "Alex Romero", "Ana Ruiz", False, "Bo"])
        self.assertEqual(initials, {"Alex Romero": "AR", "Ana Ruiz": "AR2", "Bo": "B"})

    def test_allergen_documents(self):
        milk = self.env.ref('myndaris_food_safety.allergen_milk')
        dish = self.env['myndaris.food.dish'].create({'name': "Cheesecake", 'allergen_ids': [(4, milk.id)]})
        page = self._render('myndaris_food_safety.report_allergen_chart', dish)
        self.assertIn("Cheesecake", page)
        self.assertIn("To check", page)
        with self.assertRaises(UserError):
            self.site.action_print_allergen_poster()
        self.site.allergen_page = True
        self.site.action_print_allergen_poster()
        self.assertIn("data:image/png;base64,iVBOR", self._render('myndaris_food_safety.report_allergen_poster', self.site))
        dish.is_checked = True
        self.assertEqual(dish.checked_date, fields.Date.context_today(dish))
