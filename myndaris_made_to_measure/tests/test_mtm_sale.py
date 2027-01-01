from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.fields import Command
from odoo.tests import Form, TransactionCase, new_test_user, tagged

from odoo.addons.myndaris_made_to_measure import pre_init_hook
from odoo.addons.myndaris_made_to_measure.tests.common import MadeToMeasureMixin


@tagged('post_install', '-at_install')
class TestMadeToMeasureSale(TransactionCase, MadeToMeasureMixin):
    _test_user_groups = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._create_mtm_products()
        cls.currency = cls.env.company.currency_id
        cls.pricelist = cls.env['product.pricelist'].create({'name': "Trade", 'currency_id': cls.currency.id})
        cls.partner = cls.env['res.partner'].create({'name': "Customer"})
        cls.salesman = new_test_user(cls.env, 'mtm_salesman', groups='sales_team.group_sale_salesman')

    def _create_order(self, product=None, **values):
        product = product or self.blind
        if product == self.blind:
            values = {'mtm_width': 120, 'mtm_height': 90, 'mtm_extra_ids': [Command.set(self.left.ids)], **values}
        return self.env['sale.order'].create({
            'partner_id': self.partner.id,
            'pricelist_id': self.pricelist.id,
            'order_line': [Command.create({'product_id': product.product_variant_id.id, **values})],
        })

    def _add_rule(self, **values):
        self.pricelist.item_ids = [Command.clear(), Command.create({'applied_on': '3_global', **values})]

    def test_price_and_description(self):
        line = self._create_order(
            mtm_extra_ids=[Command.set((self.left + self.guides).ids)], mtm_reference="Kitchen", product_uom_qty=2,
        ).order_line
        self.assertEqual(line.mtm_uom, 'cm')
        self.assertEqual(line.price_unit, 109)
        self.assertEqual(line.price_subtotal, 218)
        for text in ("Width 120 cm × Height 90 cm", "Control: Left", "Extras: Side guides", "Reference: Kitchen"):
            self.assertIn(text, line.name)
        line.write({'mtm_width': 160, 'mtm_extra_ids': [Command.set(self.motor.ids)], 'mtm_reference': False})
        self.assertEqual(line.price_unit, 240)
        self.assertIn("Width 160 cm", line.name)
        self.assertNotIn("Kitchen", line.name)

    def test_normal_product(self):
        product = self.env['product.product'].create({'name': "Screws", 'list_price': 7})
        line = self._create_order(product.product_tmpl_id).order_line
        self.assertEqual(line.price_unit, 7)
        self.assertFalse(line.mtm_uom)
        self.assertFalse(line.mtm_measures)

    def test_pricelist_discount(self):
        self._add_rule(compute_price='discount', price_discount=10)
        line = self._create_order().order_line
        self.assertAlmostEqual(line.price_unit * (1 - line.discount / 100), 90)

    def test_pricelist_formula(self):
        self._add_rule(compute_price='discount', base='list_price', price_discount=20, price_surcharge=5)
        self.assertAlmostEqual(self._create_order().order_line.price_unit, 85)

    def test_pricelist_fixed_price(self):
        """A fixed price is the price per metre. The products with a table keep their table."""
        self._add_rule(compute_price='fixed', fixed_price=40)
        line = self._create_order(self.glass, mtm_width=1000, mtm_height=700).order_line
        self.assertAlmostEqual(line.price_unit, 29.38, 2)
        self.assertAlmostEqual(self._create_order().order_line.price_unit, 100)
        price = self.pricelist._get_product_price(self.glass, 1.0)
        self.assertAlmostEqual(price, 12, msg="The lowest price also uses the rate of the pricelist")

    def test_pricelist_based_on_cost(self):
        self.blind.standard_price = 10
        self._add_rule(compute_price='markup', base='standard_price', price_discount=-50)
        self.assertAlmostEqual(self._create_order().order_line.price_unit, 100)

    def test_other_currency(self):
        currency = self.env['res.currency'].create({
            'name': "MTM", 'symbol': "M", 'rate_ids': [Command.create({'rate': 2.0, 'name': '2020-01-01'})],
        })
        self.env.company.currency_id.rate_ids.unlink()
        self.pricelist.currency_id = currency
        self.assertAlmostEqual(self._create_order().order_line.price_unit, 200)

    def test_calculator_matches_the_line(self):
        self._add_rule(compute_price='discount', price_discount=10)
        order = self._create_order()
        product = self.blind.product_variant_id.with_user(self.salesman)
        data = product.mtm_get_dialog_data()
        self.assertEqual([measure['range'] for measure in data['measures']], ["40 to 200 cm", "Up to 200 cm"])
        self.assertEqual(data['choices'][0]['default'], self.left.id)
        quote = product.mtm_get_quote(120, 90, self.left.ids, {
            'pricelist_id': self.pricelist.id, 'currency_id': order.currency_id.id, 'quantity': 1,
        })
        self.assertFalse(quote['errors'])
        self.assertIn("100", quote['price'])
        self.assertIn("90", quote['customer_price'])
        self.assertIn('width', product.mtm_get_quote(5, 90, self.left.ids)['errors'])

    def test_access(self):
        portal = new_test_user(self.env, 'mtm_portal', groups='base.group_portal')
        product = self.blind.product_variant_id
        with self.assertRaises(AccessError):
            product.with_user(portal).mtm_get_quote(120, 90, self.left.ids)
        with self.assertRaises(AccessError):
            self.blind.with_user(portal).read(['mtm_table'])
        with self.assertRaises(AccessError):
            self.left.with_user(portal).read(['amount'])
        self.assertTrue(self.left.with_user(self.salesman).read(['amount']))
        with self.assertRaises(AccessError):
            self.left.with_user(self.salesman).amount = 1

    def test_wrong_measures_are_refused(self):
        for values in (
            {'mtm_width': 500}, {'mtm_height': 0}, {'mtm_width': 200, 'mtm_height': 200}, {'mtm_extra_ids': False},
        ):
            with self.subTest(values=values), self.assertRaises(ValidationError), self.cr.savepoint():
                self._create_order(**values)

    def test_measures_are_needed_to_send_and_sign(self):
        """A quotation made without the window, for example from a template, is not ready until its measures are entered."""
        order = self._create_order(mtm_width=0, mtm_height=0, mtm_extra_ids=False)
        line = order.order_line
        order.write({'require_signature': True, 'prepayment_percent': 1.0})
        self.assertIn("Measures pending", line.name)
        self.assertTrue(order.mtm_show_measures)
        with self.assertRaisesRegex(UserError, "Roller Blind"):
            order.action_quotation_send()
        self.assertFalse(order._has_to_be_signed())
        self.assertFalse(order._has_to_be_paid())

        line.write({'mtm_width': 120, 'mtm_height': 90, 'mtm_extra_ids': [Command.set(self.left.ids)]})
        self.assertNotIn("Measures pending", line.name)
        self.assertFalse(order.mtm_show_measures)
        self.assertTrue(order.action_quotation_send())
        self.assertTrue(order._has_to_be_signed())
        self.assertTrue(order._has_to_be_paid())
        order.action_confirm()
        self.assertTrue(order.mtm_show_measures, "The measures can still be corrected in a confirmed order")

    def test_confirm_needs_measures(self):
        order = self._create_order(mtm_width=0, mtm_height=0, mtm_extra_ids=False)
        order.user_id = self.salesman
        with self.assertRaisesRegex(UserError, "Roller Blind"):
            order.with_user(self.salesman).action_confirm()
        order.order_line.write({'mtm_width': 120, 'mtm_height': 90, 'mtm_extra_ids': [Command.set(self.left.ids)]})
        order.with_user(self.salesman).action_confirm()
        self.assertEqual(order.state, 'sale')

    def test_change_product(self):
        """The measures stay if the new product is made in them."""
        other = self.blind.copy({'name': "Other Blind"})
        line = self._create_order().order_line
        line.product_id = other.product_variant_id
        self.assertEqual((line.mtm_width, line.mtm_height), (120, 90))
        self.assertEqual(line.mtm_extra_ids, other.mtm_extra_ids[:1], "The extras belong to the previous product")
        line.product_id = self.rail.product_variant_id
        self.assertEqual((line.mtm_width, line.mtm_uom), (120, 'cm'), "120 cm are 1.2 metres of rail")
        self.assertAlmostEqual(line.price_unit, 14.4)
        self.rail.mtm_max_width = 1
        line.product_id = self.blind.product_variant_id
        line.write({'mtm_width': 120, 'mtm_height': 90, 'mtm_extra_ids': [Command.set(self.left.ids)]})
        line.product_id = self.rail.product_variant_id
        self.assertFalse(line.mtm_width)

    def test_manual_price(self):
        line = self._create_order().order_line
        line.price_unit = 77
        line.mtm_width = 160
        self.assertEqual(line.price_unit, 77)
        line.mtm_reference = "Kitchen"
        self.assertEqual(line.price_unit, 77)
        with Form(line.order_id) as form, form.order_line.edit(0) as line_form:
            # What the window of the measures does to replace it
            line_form.technical_price_unit = line_form.price_unit
            line_form.mtm_width = 120
        self.assertEqual(line.price_unit, 100)

    def test_install_hook(self):
        """The columns and the table that the hook creates are the ones that Odoo expects, and it can run again."""
        pre_init_hook(self.env)
        self.env.cr.execute("""
            SELECT column_name, udt_name FROM information_schema.columns
            WHERE table_name = 'sale_order_line' AND column_name IN ('mtm_width', 'mtm_height', 'mtm_uom', 'mtm_reference')
        """)
        self.assertEqual(dict(self.env.cr.fetchall()), {
            'mtm_width': 'float8', 'mtm_height': 'float8', 'mtm_uom': 'varchar', 'mtm_reference': 'varchar',
        })
        field = self.env['sale.order.line']._fields['mtm_extra_ids']
        self.assertEqual(
            (field.relation, field.column1, field.column2),
            ('myndaris_mtm_extra_sale_order_line_rel', 'line_id', 'extra_id'),
        )

    def test_product_changes_after_the_quotation(self):
        order = self._create_order()
        line = order.order_line
        self.blind.write({
            'mtm_uom': 'mm', 'mtm_min_width': 400,
            'mtm_table': {'widths': [1000, 1500], 'heights': [1000], 'prices': [[90, 105]]},
        })
        line.product_uom_qty = 3
        self.assertEqual(line.mtm_measures, "Width 120 cm × Height 90 cm")
        self.assertEqual(line.price_unit, 105)

        self.blind.mtm_table = {'widths': [1000], 'heights': [1000], 'prices': [[95]]}
        line.product_uom_qty = 4
        self.assertEqual(line.price_unit, 105, "The size is not made any more: the price does not change")
        copy = order.copy().order_line
        self.assertFalse(copy.mtm_width, "The copy asks for the measures again")
        self.assertTrue(self._create_order(mtm_width=800, mtm_height=900).copy().order_line.mtm_width)

    def test_used_extras_are_archived(self):
        line = self._create_order(mtm_extra_ids=[Command.set((self.left + self.guides).ids)]).order_line
        self.blind.mtm_extra_ids = [Command.delete(self.guides.id), Command.delete(self.blackout.id)]
        self.assertFalse(self.guides.active)
        self.assertFalse(self.blackout.exists())
        self.assertIn(self.guides, line.mtm_extra_ids)
        self.assertNotIn(self.guides.id, [extra['id'] for extra in self.blind._mtm_get_form_values()['extras']])

    def test_order_form(self):
        with Form(self.env['sale.order']) as form:
            form.partner_id = self.partner
            with form.order_line.new() as line:
                line.product_id = self.glass.product_variant_id
                self.assertTrue(line.mtm_enabled)
                line.mtm_width = 1000
                line.mtm_height = 700
                self.assertAlmostEqual(line.price_unit, 36.72)
        self.assertEqual(form.record.order_line.mtm_uom, 'mm')

    def test_workshop_sheet(self):
        order = self._create_order(mtm_reference="Kitchen", product_uom_qty=2)
        order.order_line = [
            Command.create({'product_id': self.rail.product_variant_id.id, 'mtm_width': 2.35}),
            Command.create({'product_id': self.glass.product_variant_id.id}),
            Command.create({'product_id': self.env['product.product'].create({'name': "Screws"}).id}),
        ]
        content = self.env['ir.actions.report']._render_qweb_html(
            'myndaris_made_to_measure.report_workshop_sheet', order.ids)[0].decode()
        for text in ("Width 120 cm × Height 90 cm", "Kitchen", "Left", "2.16 m²", "2.35 m", "Measures not entered", "Screws"):
            self.assertIn(text, content)
