from odoo.fields import Command
from odoo.tests import tagged

from .common import QuickOrderCase


@tagged('post_install', '-at_install')
class TestQuickOrderLines(QuickOrderCase):

    def _create_shirt(self, create_variant='always', **value):
        attribute = self.env['product.attribute'].create({
            'name': "Size", 'create_variant': create_variant,
            'value_ids': [Command.create({'name': "S"}), Command.create({'name': "L", **value})]})
        template = self.env['product.template'].create({
            'name': "Work shirt", 'list_price': 10, 'is_published': True, 'taxes_id': [Command.clear()],
            'attribute_line_ids': [Command.create({
                'attribute_id': attribute.id, 'value_ids': [Command.set(attribute.value_ids.ids)]})]})
        template.product_variant_ids.default_code = 'SHIRT'
        return template.product_variant_ids

    def test_reference_barcode_and_name(self):
        for text, match in (
            ('DESK-01', 'default_code'), ('desk-01', 'default_code'), ('Desk-01', 'default_code'),
            (' DESK-01 ', 'default_code'), ('8400000000017', 'barcode'), ('oak DESK', 'name'),
        ):
            with self.subTest(text=text):
                line = self.check((text, 2))[0]
                self.assertEqual((line['status'], line['match'], line['quantity']), ('ok', match, 2))
                self.assertEqual(line['product']['id'], self.desk.id)
                self.assertEqual(line['amount'], 200)

    def test_wildcards_are_only_characters(self):
        self.assertEqual({line['status'] for line in self.check(('DESK_01', 1), ('%', 1), ('DES%', 1))}, {'not_found'})
        self.assertFalse(self.ask('search', text='%%')['products'])
        self.assertFalse(self.ask('search', text='__')['products'])

    def test_hidden_products_answer_like_unknown_ones(self):
        other_website = self.env['website'].create({'name': "Other shop"})
        hidden = [
            self._create_product("Secret one", 'HIDDEN', 5, is_published=False),
            self._create_product("Secret two", 'HIDDEN', 5, sale_ok=False),
            self._create_product("Secret three", 'HIDDEN', 5, website_id=other_website.id),
            self._create_product("Secret four", 'HIDDEN', 5),
        ]
        hidden[-1].product_tmpl_id.active = False
        for user in (None, self.anna, self.env.ref('base.user_admin')):
            with self.subTest(user=user and user.login):
                self.authenticate(user and user.login, user and ('admin' if user.login == 'admin' else user.login))
                by_text = self.check(('HIDDEN', 3))[0]
                unknown = self.check(('NOTHING', 3))[0]
                self.assertEqual({**by_text, 'text': ''}, {**unknown, 'text': ''})
                self.assertEqual(unknown['status'], 'not_found')
                unknown = self.ask('check', lines=[{'product_id': 2 ** 31 - 1, 'quantity': 3}])['lines']
                for product in hidden:
                    self.assertEqual(
                        self.ask('check', lines=[{'product_id': product.id, 'quantity': 3}])['lines'], unknown)
                self.assertFalse(self.ask('search', text='Secret')['products'])
                self.assertFalse(self.add(('HIDDEN', 1), (hidden[0], 1))['added'])

    def test_only_the_chosen_categories(self):
        furniture, tables = self.env['product.public.category'].create([{'name': "Furniture"}, {'name': "Tables"}])
        tables.parent_id = furniture
        self.desk.public_categ_ids = tables
        self.website.myndaris_quick_order_category_ids = furniture
        self.assertEqual([line['status'] for line in self.check(('DESK-01', 1), ('LAMP-22', 1))], ['ok', 'not_found'])

    def test_same_reference_in_several_variants(self):
        small, large = self._create_shirt()
        line = self.check(('SHIRT', 2))[0]
        self.assertEqual(line['status'], 'choose')
        self.assertEqual([choice['id'] for choice in line['choices']], [small.id, large.id])
        line = self.check((large, 2))[0]
        self.assertEqual((line['status'], line['product']['name']), ('ok', "Work shirt (L)"))
        for text, found in (('shirt', small | large), ('shirt L', large)):
            self.assertEqual([product['id'] for product in self.ask('search', text=text)['products']], found.ids)

    def test_products_with_options_are_refused(self):
        combo = self.env['product.combo'].create({
            'name': "Lamps", 'combo_item_ids': [Command.create({'product_id': self.lamp.id})]})
        products = [
            self._create_shirt(create_variant='no_variant')[0],
            self._create_shirt(is_custom=True)[1],
            self._create_product("Desk and lamp", 'PACK', 110, type='combo', combo_ids=[Command.set(combo.ids)]),
        ]
        for product in products:
            line = self.check((product, 1))[0]
            self.assertEqual(line['status'], 'configure')
            self.assertIn('/shop/', line['product']['url'])
            self.assertFalse(self.add((product, 1))['added'])

    def test_repeated_references_are_added_up(self):
        lines = self.check(('DESK-01', 5), ('LAMP-22', 1), ('desk-01', 3), (self.desk, 2), ('X', 1), ('x', 1))
        self.assertEqual([(line['key'], line['quantity']) for line in lines], [('0', 10), ('1', 1), ('4', 2)])
        self.assertEqual(lines[0]['merged_keys'], ['2', '3'])
        self.assertIn('5 + 3 + 2 = 10', lines[0]['notes'][0])

    def test_quantities_are_corrected(self):
        for asked, quantity, has_note in (
            ('2,5', 3, True), ('4.0', 4, False), ('lots', 1, True), ('0', 1, True), (-2, 1, True), (None, 1, False),
            ('', 1, False), ('99999999999', 1, True), ([1], 1, True), ('10 pcs', 10, False), ('3 boxes', 3, True),
            ('1,000', 1000, False), ('1.000', 1, True),
        ):
            with self.subTest(asked=asked):
                line = self.check(('DESK-01', asked))[0]
                self.assertEqual((line['quantity'], bool(line['notes'])), (quantity, has_note))

    def test_quantity_limited_by_the_shop(self):
        def verify(order, line, product_id, quantity, *args, **kwargs):
            return min(quantity, {self.desk.id: 8, self.lamp.id: 0}.get(product_id, quantity)), ''
        self.patch(self.registry['sale.order'], '_verify_updated_quantity', verify)
        desk, lamp, chair = self.check(('DESK-01', 50), ('LAMP-22', 1), ('CHAIR-5', 1))
        self.assertEqual((desk['status'], desk['quantity'], len(desk['notes'])), ('ok', 8, 1))
        self.assertEqual((lamp['status'], chair['status']), ('unavailable', 'ok'))
        self.assertEqual(self.add(('DESK-01', 5))['lines'][0]['quantity'], 5)
        # The 5 that are already in the cart also count.
        self.assertEqual(self.check(('DESK-01', 50))[0]['quantity'], 3)

    def test_stock_text(self):
        if 'allow_out_of_stock_order' not in self.env['product.template']._fields:
            self.skipTest("The shop has no stock information")
        self.desk.write({
            'is_storable': True, 'allow_out_of_stock_order': False, 'show_availability': True,
            'available_threshold': 10})
        free = 7

        def verify(order, line, product_id, quantity, *args, **kwargs):
            return quantity if self.desk.allow_out_of_stock_order else min(quantity, free), ''
        self.patch(self.registry['sale.order'], '_verify_updated_quantity', verify)
        self.patch(self.registry['website'], '_get_product_available_qty', lambda *args, **kwargs: free)
        self.assertEqual(self.check(('DESK-01', 1))[0]['stock'], '7 Units in stock')
        self.desk.show_availability = False
        self.assertFalse(self.check(('DESK-01', 1))[0]['stock'])
        free = 0
        line = self.check(('DESK-01', 1))[0]
        self.assertEqual((line['status'], line['stock']), ('unavailable', ''))
        self.assertIn('no stock', line['message'])
        self.desk.out_of_stock_message = '<p>Back in May</p>'
        self.assertEqual(self.check(('DESK-01', 1))[0]['message'], 'Back in May')
        self.desk.allow_out_of_stock_order = True
        line = self.check(('DESK-01', 1))[0]
        self.assertEqual((line['status'], line['stock']), ('ok', 'Back in May'))

    def test_maximum_number_of_lines(self):
        self.website.myndaris_quick_order_max_lines = 2
        answer = self.ask('check', lines=self.get_lines(('DESK-01', 1), ('LAMP-22', 1), ('CHAIR-5', 1)))
        self.assertEqual(len(answer['lines']), 2)
        self.assertIn('2', answer['notice'])

    def test_strange_requests(self):
        for lines in (None, 'DESK-01', [1, None, {}, {'text': ''}, {'product_id': '1'}, {'product_id': 2 ** 40}]):
            self.assertEqual(self.ask('check', lines=lines)['lines'], [])

    def test_import(self):
        answer = self.ask('import', text='Reference;Quantity\nDESK-01;1,000\nUNKNOWN;2\nLAMP-22;0\nDESK-01;5')
        self.assertEqual(
            [(line['status'], line['quantity']) for line in answer['lines']], [('ok', 1005), ('not_found', 2)])
        self.assertEqual((answer['title'], answer['level'], answer['notice']), ("Lines read: 3", 'info', ''))
        self.assertEqual((answer['without_quantity'], answer['over_limit']), (1, 0))
        self.assertIn('error', self.ask('import', text=''))
        self.assertIn('error', self.ask('import', text='A;1\n' * 60000))

    def test_import_says_what_it_does_not_read(self):
        # The first line has a product of the shop, not the titles.
        answer = self.ask('import', text='DESK-01;ten\nLAMP-22;5')
        self.assertEqual([(line['text'], line['quantity']) for line in answer['lines']],
                         [('DESK-01', 1), ('LAMP-22', 5)])
        self.assertIn('ten', answer['lines'][0]['notes'][0])
        answer = self.ask('import', text='Artikelnr;Stk\nLAMP-22;5')
        self.assertEqual([line['text'] for line in answer['lines']], ['LAMP-22'])
        self.assertIn('Artikelnr', answer['notice'])
        self.assertEqual(answer['level'], 'info')
        for text, notice in (('DESK-01;Desk\nLAMP-22;Lamp', '1 of each'), ('DESK-01;9;5\nLAMP-22;7;5', 'column 3')):
            answer = self.ask('import', text=text)
            self.assertEqual(answer['level'], 'warning')
            self.assertIn(notice, answer['notice'])
        self.website.myndaris_quick_order_max_lines = 1
        answer = self.ask('import', text='DESK-01;1\nLAMP-22;5')
        self.assertEqual((len(answer['lines']), answer['over_limit'], answer['level']), (1, 1, 'warning'))

    def test_packaging(self):
        self.enable('uom.group_uom')
        pack = self.env.ref('uom.product_uom_pack_6')
        self.desk.product_tmpl_id.uom_ids = pack
        self.env['product.uom'].create({
            'product_id': self.desk.id, 'uom_id': pack.id, 'barcode': '8400000000123'})
        unit, box = self.check(('DESK-01', 2), ('8400000000123', 2))
        self.assertEqual([uom['id'] for uom in unit['uoms']], [self.desk.uom_id.id, pack.id])
        self.assertEqual((unit['uom_id'], unit['amount']), (self.desk.uom_id.id, 200))
        self.assertEqual((box['uom_id'], box['amount']), (pack.id, 1200))
        self.assertEqual(self.add(('DESK-01', 2), ('8400000000123', 2))['added'], 2)
        self.assertEqual(self.get_cart().order_line.product_uom_id, self.desk.uom_id | pack)
