from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, ValidationError
from odoo.fields import Command
from odoo.tests import Form, TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger
from odoo.tools.convert import convert_file

from .common import CalculatorMixin


@tagged('post_install', '-at_install')
class TestCalculator(CalculatorMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env['website'].search([], limit=1)
        cls.calculator = cls._create_calculator()

    def _get_results(self, inputs=None):
        calculation = self.calculator._calculate(inputs)
        return {result.code: number for result, number in calculation['results']}, calculation

    def _get_line(self, code):
        return next(line for line in [*self.calculator.field_ids, *self.calculator.result_ids] if line.code == code)

    def test_initial_results(self):
        results, calculation = self._get_results()
        self.assertAlmostEqual(results['total'], 20 * 60.5 * 1.1)
        self.assertEqual(results['boxes'], 10)
        self.assertEqual(
            [(field.code, text) for field, text in calculation['answers']],
            [('area', '20\N{NO-BREAK SPACE}m²'), ('price', 'Oak'), ('remove', 'No')])

    def test_results_of_a_visitor(self):
        results, calculation = self._get_results({
            'area': '10.5', 'price': self._get_choice(self.calculator, "Vinyl"), 'remove': '1', 'level': '3'})
        self.assertFalse(calculation['errors'])
        self.assertAlmostEqual(results['total'], 10.5 * 33 * 1.1 + 30)

    def test_hidden_field_counts_as_zero(self):
        results, calculation = self._get_results({
            'area': '10', 'price': self._get_choice(self.calculator, "Vinyl"), 'remove': '', 'level': '3'})
        self.assertAlmostEqual(results['total'], 10 * 25 * 1.1)
        self.assertNotIn('level', [field.code for field, _text in calculation['answers']])

    def test_wrong_values_of_a_visitor(self):
        other_choice = self.env.ref('myndaris_calculator.calculator_paint').field_ids.choice_ids[0]
        for inputs, wrong in (
            ({}, {'area', 'price'}),
            ({'area': '4', 'price': str(other_choice.id)}, {'area', 'price'}),
            ({'area': '101', 'price': '1 or 1'}, {'area', 'price'}),
            ({'area': 'nan', 'price': None}, {'area', 'price'}),
            ({'area': ['5'], 'price': {'a': 1}}, {'area', 'price'}),
            ({'area': '1e400', 'price': '-1', 'remove': '1', 'level': '-1'}, {'area', 'price', 'level'}),
        ):
            with self.subTest(inputs=inputs):
                results, calculation = self._get_results(inputs)
                self.assertEqual(set(calculation['errors']), wrong)
                self.assertIsNone(results['total'])
        self.assertIn("5 and 100", self._get_results({})[1]['errors']['area'])

    def test_number_format(self):
        total = self._get_line('total')
        eur = self.env.ref('base.EUR')
        eur.position = 'after'
        self.assertEqual(total._format_result(1234567.891), '1,234,567.89\N{NO-BREAK SPACE}€')
        eur.position = 'before'
        self.assertEqual(total._format_result(-0.001), '€\N{NO-BREAK SPACE}0.00')
        self.assertEqual(total._format_result(None), '—')
        self.env['res.lang']._activate_lang('es_ES')
        self.assertEqual(self.calculator.with_context(lang='es_ES')._format_number(1234567.125, 2), '1.234.567,13')

    def test_formulas_are_checked(self):
        total, boxes, level = self._get_line('total'), self._get_line('boxes'), self._get_line('level')
        for line, vals in (
            (total, {'formula': 'area * nothing'}),
            (total, {'formula': 'area *'}),
            (total, {'formula': 'boxes + 1'}),  # it is calculated after
            (total, {'formula': 'total + 1'}),
            (level, {'visible_if': 'total > 1'}),
            (level, {'visible_if': 'level > 1'}),
            (boxes, {'code': 'area'}),
            (boxes, {'code': 'min'}),
            (boxes, {'code': 'my boxes'}),
            (self._get_line('area'), {'code': 'surface'}),  # used by the formulas
        ):
            with self.subTest(vals=vals), self.assertRaises(ValidationError), self.cr.savepoint():
                line.write(vals)
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self._get_line('remove').unlink()

    def test_rename_a_field_and_its_formulas_together(self):
        self.calculator.write({
            'field_ids': [Command.update(self._get_line('area').id, {'code': 'surface'})],
            'result_ids': [
                Command.update(self._get_line('total').id, {'formula': 'surface * price * margin'}),
                Command.update(self._get_line('boxes').id, {'formula': 'surface'}),
            ],
        })
        self.assertEqual(self._get_results()[0]['boxes'], 20)

    def test_settings_of_the_fields_are_checked(self):
        area, price = self._get_line('area'), self._get_line('price')
        for line, vals in (
            (area, {'max_value': 5, 'default_value': 5}),
            (area, {'default_value': 200}),
            (area, {'step': 0}),
            (area, {'step': 10}),  # 5, 15 ... 95: it never stops at 100
            (area, {'default_value': 20.3}),
            (self._get_line('level'), {'min_value': 10, 'max_value': 5, 'default_value': 10}),
            (price, {'choice_ids': [Command.clear()]}),
            (self._get_line('total'), {'decimals': 9}),
            (self.calculator, {'accent_color': 'red; background: url(x)'}),
            (self.calculator, {'contact_privacy_url': 'javascript:alert(1)'}),
        ):
            with self.subTest(vals=vals), self.assertRaises(ValidationError), self.cr.savepoint():
                line.write(vals)

    def test_a_slider_only_stops_at_its_steps(self):
        area = self._get_line('area')
        with self.assertRaisesRegex(ValidationError, r"stop at 20\.3\. The nearest value is 20\.5\."), self.cr.savepoint():
            area.default_value = 20.3
        with self.assertRaisesRegex(ValidationError, r"stop at 6\. The nearest value is 9\."), self.cr.savepoint():
            area.write({'max_value': 6, 'default_value': 5, 'step': 4})
        area.write({'min_value': 1, 'max_value': 1.6, 'default_value': 1.3, 'step': 0.1})
        self.assertEqual(self._get_results()[0]['boxes'], 1)

    def test_number_without_maximum(self):
        level = self._get_line('level')
        level.write({'min_value': -20, 'max_value': 0})
        self.assertEqual(level._read_input('1000'), 1000)
        self.assertIsNone(level._read_input('-21'))
        self.assertIn("-20 or more", level._get_input_error())
        level.max_value = 5
        self.assertIsNone(level._read_input('6'))

    def test_result_too_big(self):
        boxes = self._get_line('boxes')
        boxes.formula = 'area ^ 100'
        self.assertIsNone(self._get_results()[0]['boxes'])
        self.assertTrue(boxes.has_error)
        self.assertIn("too big", boxes.preview)
        self.assertEqual(self.calculator._get_card_values(self.website)['results'][-1]['text'], '—')

    def test_names_are_made_from_the_labels(self):
        calculator = self.env['myndaris.calculator'].create({
            'name': "Names",
            'field_ids': [
                Command.create({'label': "Área del salón (m²)"}),
                Command.create({'label': "Área del salón (m²)"}),
                Command.create({'label': "2 rooms"}),
                Command.create({'label': "Max"}),
                Command.create({'label': "Ширина"}),
            ],
        })
        self.assertEqual(calculator.field_ids.mapped('code'), ['area_del_salon_m2', 'area_del_salon_m2_2', 'n_2_rooms', 'max_2', 'n'])

    def test_preview_in_the_form(self):
        with Form(self.calculator) as form:
            with form.result_ids.edit(2) as line:
                line.formula = 'area * 2'
                self.assertEqual(line.preview, '40')
                line.formula = 'area * '
                self.assertTrue(line.has_error)
                self.assertIn("missing", line.preview)
                line.formula = 'area / 4'
        self.assertEqual(self._get_results()[0]['boxes'], 5)

    def test_copy(self):
        copied = self.calculator.copy()
        self.assertEqual(copied.name, "Floor (copy)")
        self.assertFalse(copied.is_published)
        self.assertEqual(copied.field_ids.choice_ids.mapped('label'), ["Vinyl", "Oak"])
        self.assertEqual(copied.result_ids.mapped('preview'), self.calculator.result_ids.mapped('preview'))

    def test_readable_text_on_any_color(self):
        self.assertFalse(self.calculator._get_style())
        self.calculator.accent_color = '#0E7C6F'
        self.assertIn('#ffffff', self.calculator._get_style())
        self.calculator.accent_color = '#F2C14E'
        self.assertIn('#000000', self.calculator._get_style())

    def test_examples(self):
        for name in ('paint', 'renovation', 'savings'):
            calculator = self.env.ref(f'myndaris_calculator.calculator_{name}')
            self.assertFalse(calculator.is_published, "The prices of the examples are not the ones of the company")
            calculation = calculator._calculate()
            self.assertFalse(calculation['errors'])
            self.assertNotIn(None, [number for _result, number in calculation['results']])
            self.assertFalse(any(calculator.result_ids.mapped('has_error')))

    def test_deleted_examples_do_not_come_back(self):
        """ Updating the module respects what the company did with the examples. """
        paint = self.env.ref('myndaris_calculator.calculator_paint')
        paint.write({
            'field_ids': [
                Command.delete(self.env.ref('myndaris_calculator.calculator_paint_price').id),
                Command.create({'label': "Our price", 'code': 'price', 'default_value': 30}),
            ],
            'result_ids': [Command.delete(self.env.ref('myndaris_calculator.calculator_paint_surface').id)],
        })
        self.env.ref('myndaris_calculator.calculator_savings').unlink()
        fields_before, results_before = paint.field_ids, paint.result_ids
        convert_file(self.env, 'myndaris_calculator', 'data/calculator_examples.xml', {}, mode='update')
        paint.invalidate_recordset()
        self.assertEqual(paint.field_ids, fields_before)
        self.assertEqual(paint.result_ids, results_before)
        for name in ('paint_price', 'paint_price_1', 'paint_surface', 'savings', 'savings_current'):
            self.assertFalse(self.env.ref(f'myndaris_calculator.calculator_{name}', raise_if_not_found=False), name)

    def test_block_of_each_website(self):
        """ A new block gets a published calculator of its website, and never the one of another website. """
        Calculator = self.env['myndaris.calculator']
        other_website = self.env['website'].create({'name': "Other"})
        other = self._create_calculator(sequence=-5, is_published=True, website_id=other_website.id)
        self.calculator.write({'sequence': 5, 'is_published': True})
        self.assertEqual(Calculator._get_block_calculator(other_website), other)
        self.assertEqual(Calculator._get_block_calculator(self.website), self.calculator)
        self.calculator.active = False
        self.assertNotIn(Calculator._get_block_calculator(self.website), self.calculator | other)

    def _submit(self, **values):
        return self.env['myndaris.calculator.request']._submit(
            self.calculator, {'name': "Ana <b>Ruiz</b>", 'email': 'ana@example.com', 'message': "Hello <i>you</i>", **values},
            {'area': '10', 'price': self._get_choice(self.calculator, "Vinyl")}, self.website)

    def test_request_is_sent_only_to_the_responsible_user(self):
        user = new_test_user(self.env, 'calculator_sales', groups='base.group_user', notification_type='email')
        self.calculator.user_id = user
        request = self._submit()
        self.assertEqual(request.user_id, user)
        self.assertEqual(request.company_id, self.website.company_id)
        self.assertIn('275.00', request.result)
        self.assertIn("Vinyl", request.details)
        self.assertIn("Secret margin", request.details)
        message = request.message_ids.filtered('partner_ids')
        self.assertEqual(message.partner_ids, user.partner_id)
        self.assertEqual(message.notified_partner_ids, user.partner_id)
        self.assertIn("Ana &lt;b&gt;Ruiz&lt;/b&gt;", message.body)
        self.assertIn("Hello &lt;i&gt;you&lt;/i&gt;", message.body)
        self.assertNotIn('ana@example.com', (message.notification_ids.mail_mail_id.email_to or ''))

    def test_request_without_responsible_user(self):
        request = self._submit()
        self.assertFalse(request.message_ids.filtered('partner_ids'))
        self.assertFalse(request.has_opportunity)

    def test_access_rights(self):
        request = self._submit()
        employee = new_test_user(self.env, 'calculator_employee', groups='base.group_user')
        editor = new_test_user(self.env, 'calculator_editor', groups='base.group_user,website.group_website_restricted_editor')
        with self.assertRaises(AccessError), mute_logger('odoo.addons.base.models.ir_rule'):
            request.with_user(employee).check_access('read')
        self.assertEqual(request.with_user(editor).name, request.name)
        request.user_id = employee
        request.with_user(employee).state = 'contacted'
        with self.assertRaises(AccessError):
            request.with_user(employee).unlink()
        with self.assertRaises(AccessError):
            self.calculator.with_user(editor).name = "Other"
        public = self.env.ref('base.public_user')
        with self.assertRaises(AccessError), mute_logger('odoo.addons.base.models.ir_rule'):
            self.calculator.with_user(public).check_access('read')
        self.calculator.is_published = True
        self.assertEqual(self.calculator.with_user(public).name, "Floor")
        for records in (self.calculator.field_ids, self.calculator.field_ids.choice_ids, self.calculator.result_ids):
            with self.subTest(model=records._name), self.assertRaises(AccessError):
                records.with_user(public).check_access('read')
        with self.assertRaises(AccessError):
            request.with_user(public).check_access('read')

    def test_menus(self):
        """ The responsible users find their requests in the menu, also if they cannot edit the website. """
        requests, calculators = (
            self.env.ref(f'myndaris_calculator.{name}').id for name in ('calculator_request_menu', 'calculator_menu'))
        employee = new_test_user(self.env, 'calculator_employee', groups='base.group_user')
        visible = self.env['ir.ui.menu'].with_user(employee)._visible_menu_ids()
        self.assertIn(requests, visible)
        self.assertNotIn(calculators, visible)
        editor = new_test_user(self.env, 'calculator_editor', groups='base.group_user,website.group_website_restricted_editor')
        visible = self.env['ir.ui.menu'].with_user(editor)._visible_menu_ids()
        self.assertIn(requests, visible)
        self.assertIn(calculators, visible)

    def test_lost_opportunity(self):
        if 'crm.lead' not in self.env:
            self.skipTest("The CRM app is not installed")
        request = self._submit()
        self.assertTrue(request.has_opportunity)
        self.env['crm.lead'].browse(request.crm_lead_id).action_set_lost()
        request.invalidate_recordset(['has_opportunity'])
        self.assertTrue(request.has_opportunity)

    def test_other_company(self):
        company = self.env['res.company'].create({'name': "Other"})
        other_website = self.env['website'].create({'name': "Other", 'company_id': company.id})
        self.calculator.website_id = other_website
        designer = new_test_user(self.env, 'calculator_designer', groups='website.group_website_designer,base.group_user')
        for records in (self.calculator, self.calculator.field_ids, self.calculator.field_ids.choice_ids, self.calculator.result_ids):
            with self.subTest(model=records._name):
                self.assertFalse(records.with_user(designer).search([('id', 'in', records.ids)]))

    def test_old_requests_are_deleted(self):
        old, new = self._submit(), self._submit()
        old.flush_recordset()
        self.env.cr.execute(
            "UPDATE myndaris_calculator_request SET create_date = %s WHERE id = %s",
            (fields.Datetime.now() - timedelta(days=100), old.id))
        old.invalidate_recordset(['create_date'])
        self.website.myndaris_calculator_retention = 0
        old._gc_old_requests()
        self.assertTrue(old.exists())
        self.website.myndaris_calculator_retention = 3
        old._gc_old_requests()
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())
