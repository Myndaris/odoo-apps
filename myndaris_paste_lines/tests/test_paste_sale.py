import base64

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

from .common import PasteLinesCase


@tagged('post_install', '-at_install')
class TestPasteSale(PasteLinesCase):

    def setUp(self):
        super().setUp()
        self.order = self.env['sale.order'].with_user(self.salesman).create({'partner_id': self.partner.id})

    def test_adds_lines_found_in_several_ways(self):
        lines = self.paste(self.order, 'Ref\tName\tQty\n00123\tWhatever\t4\n8400000000017\t\t2\n\tfloor LAMP\t3')
        self.assertEqual(lines.product_id, self.chair + self.table + self.lamp)
        self.assertEqual(lines.mapped('product_uom_qty'), [4, 2, 3])
        self.assertEqual(lines.mapped('price_unit'), [40, 150, 60])

    def test_lower_case_and_hidden_spaces(self):
        results = self.check(self.order, ' tab-1\u00a0\t2')
        self.assertEqual((results[0]['product']['id'], results[0]['state']), (self.table.id, 'ready'))

    def test_lost_zeros_are_only_proposed(self):
        result = self.check(self.order, 'Ref\tQty\n123\t4')[0]
        self.assertEqual((result['state'], result['product'], result['candidates'][0]['id']), ('problem', False, self.chair.id))

    def test_several_products_with_the_same_code(self):
        other = self.env['product.product'].create({'name': "Another table", 'default_code': 'TAB-1'})
        result = self.check(self.order, 'Ref\tQty\nTAB-1\t4')[0]
        self.assertEqual({candidate['id'] for candidate in result['candidates']}, {self.table.id, other.id})
        rows, options = self.read_rows(self.order, 'Ref\tQty\nTAB-1\t4')
        with self.assertRaises(UserError):
            self.order.myndaris_paste_add(rows, options)
        rows[0]['product_id'] = other.id
        self.order.myndaris_paste_add(rows, options)
        self.assertEqual(self.order.order_line.product_id, other)

    def test_variants_by_name(self):
        variants = self.create_variants("Paste mug", ["White", "Black"])
        result = self.check(self.order, 'Name\tQty\nPaste mug\t4\nPaste mug (Black)\t2')
        self.assertEqual(len(result[0]['candidates']), 2)
        self.assertEqual(result[1]['product']['id'], variants[1].id)

    def test_products_that_cannot_be_sold(self):
        self.lamp.sale_ok = False
        combo = self.env['product.combo'].create({'name': "Sofas", 'combo_item_ids': [Command.create({'product_id': self.chair.id})]})
        self.env['product.product'].create({'name': "Set", 'default_code': 'SET', 'type': 'combo', 'combo_ids': [Command.set(combo.ids)]})
        results = self.check(self.order, 'Name\tQty\nSOF-1\t4\nFloor lamp\t2\nSET\t1')
        self.assertEqual([result['state'] for result in results], ['problem'] * 3)
        self.assertIn("archived", results[0]['messages'][0]['text'])
        self.assertIn("not for sale", results[1]['messages'][0]['text'])
        self.assertIn("combo", results[2]['messages'][0]['text'])

    def test_sections_notes_and_totals(self):
        text = f"Name\tQty\tPrice\nLiving room\t\t\nOak table\t1\t150\n{'Please deliver in the morning. ' * 3}\t\t\nTotal\t\t150"
        lines = self.paste(self.order, text)
        self.assertEqual(lines.mapped('display_type'), ['line_section', False, 'line_note'])
        self.assertEqual(lines[0].name, "Living room")

    def test_unknown_products_are_not_sections_or_totals(self):
        text = 'Ref\tName\tQty\nTAB-1\t\t1\nXX-99\t\t\nWB-90\tGlass whiteboard\t\n\tTotal Quartz 9000\t12\n\tIVA stamp\t3\n\tTotal\t'
        results = self.check(self.order, text)
        self.assertEqual([result['type'] for result in results], ['product', 'skip', 'skip', 'product', 'product', 'skip'])
        self.assertEqual([result['state'] for result in results], ['ready', 'warning', 'warning', 'problem', 'problem', 'info'])
        self.assertEqual(results[2]['messages'][0]['text'], "Product not found.")

    def test_strange_numbers(self):
        results = self.check(self.order, 'Ref\tQty\nTAB-1\t-3\nTAB-1\t50000\nTAB-1\tmany\nTAB-1\t1.234')
        self.assertEqual([result['state'] for result in results], ['warning', 'warning', 'problem', 'warning'])

    def test_order_form_with_few_quantities(self):
        text = 'Ref\tName\tQty\nTAB-1\tOak table\t\n00123\tOak chair\t4\n\tFloor lamp\t0\nSOF-1\tOld sofa\t'
        results = self.check(self.order, text)
        self.assertEqual([result['type'] for result in results], ['skip', 'product', 'skip', 'skip'])
        self.assertEqual([result['no_quantity'] for result in results], [True, False, False, True])
        self.assertEqual(results[0]['messages'], [{'level': 'info', 'text': "Without quantity: it is skipped."}])
        rows, options = self.read_rows(self.order, text)
        rows[0].update(type='product', quantity=1)
        self.order.myndaris_paste_add(rows, options)
        self.assertEqual(self.order.order_line.product_id, self.table + self.chair)
        self.assertEqual(self.order.order_line.mapped('product_uom_qty'), [1, 4])

    def test_list_without_any_quantity(self):
        for text in ('Ref\tQty\nTAB-1\t\n00123\t', 'TAB-1\n00123'):
            results = self.check(self.order, text)
            self.assertEqual([(result['type'], result['quantity'], result['state']) for result in results], [('product', 1, 'warning')] * 2)

    def test_products_that_look_like_titles(self):
        self.env['product.product'].create({'name': "Sticky note"})
        for text in ('Sticky note\t5\tUnits\nOak chair\t2\tUnits', 'Sticky note\tUnits\nOak chair\tUnits'):
            table = self.order.myndaris_paste_read({'text': text})
            self.assertEqual(table['header'], -1)
            self.assertEqual([result['product']['name'] for result in self.check(self.order, text)], ["Sticky note", "[00123] Oak chair"])

    def test_codes_with_other_capital_letters(self):
        self.chair.default_code = 'Chair-01'
        self.lamp.default_code = 'TS-9 '
        self.table.barcode = 'Table_bar'
        for code, product in (
            ('CHAIR-01', self.chair), ('chair-01', self.chair), ('Chair-01', self.chair), ('TS-9', self.lamp), ('TABLE_BAR', self.table),
        ):
            with self.subTest(code=code):
                result = self.check(self.order, f'Ref\tQty\n{code}\t4')[0]
                self.assertEqual((result['product'] and result['product']['id'], result['state']), (product.id, 'ready'))

    def test_email_with_greeting(self):
        text = 'Hello,\nplease send us:\n10 x TAB-1\n2 x Oak chair\nFloor lamp\nThanks\nJohn'
        results = self.check(self.order, text)
        self.assertEqual([result['type'] for result in results], ['skip', 'skip', 'product', 'product', 'product', 'skip', 'skip'])
        self.assertEqual([result['state'] for result in results], ['warning', 'warning', 'ready', 'ready', 'warning', 'warning', 'warning'])
        self.assertEqual(self.paste(self.order, text).mapped('product_uom_qty'), [10, 2, 1])

    def test_price_in_another_currency(self):
        euro, dollar = self.env.ref('base.EUR'), self.env.ref('base.USD')
        other = dollar if self.order.currency_id == euro else euro
        own = self.order.currency_id
        for price, is_other in ((f'150 {other.symbol}', True), (f'{other.name} 150', True), (f'150 {own.symbol}', False), (f'150 {own.name}', False), ('150', False)):
            with self.subTest(price=price):
                text = f'Ref\tQty\tPrice\nTAB-1\t2\t{price}'
                result = self.check(self.order, text, use_prices=True)[0]
                self.assertEqual(result['state'], 'warning' if is_other else 'ready')
                self.assertEqual(self.check(self.order, text)[0]['pasted_price'], None if is_other else 150)

    def test_quantity_written_in_the_window(self):
        rows, options = self.read_rows(self.order, 'Ref\tQty\nTAB-1\tmany')
        rows[0]['quantity'] = 2.5
        self.assertEqual(self.order.myndaris_paste_check(rows, options)[0]['quantity'], 2.5)

    def test_prices_of_odoo_or_of_the_list(self):
        text = 'Ref\tQty\tPrice\nTAB-1\t2\t120,50 €'
        line = self.paste(self.order, text)
        self.assertEqual(line.price_unit, 150)
        line = self.paste(self.order, text, use_prices=True)
        self.assertEqual(line.price_unit, 120.5)
        line.product_uom_qty = 10
        self.assertEqual(line.price_unit, 120.5, "a pasted price has to stay as if it had been typed")

    def test_very_different_price(self):
        result = self.check(self.order, 'Ref\tQty\tPrice\nTAB-1\t2\t1,50', use_prices=True)[0]
        self.assertEqual((result['state'], result['subtotal']), ('warning', 3))

    def test_pricelist(self):
        self.order.pricelist_id = self.env['product.pricelist'].create({
            'name': "Hotels", 'item_ids': [Command.create({'compute_price': 'fixed', 'fixed_price': 99, 'min_quantity': 10})]})
        results = self.check(self.order, 'Ref\tQty\nTAB-1\t2\nTAB-1\t10')
        self.assertEqual([result['unit_price'] for result in results], [150, 99])
        lines = self.paste(self.order, 'Ref\tQty\nTAB-1\t2\nTAB-1\t10')
        self.assertEqual(lines.mapped('price_unit'), [150, 99])

    def test_discount(self):
        text = 'Ref\tQty\tDiscount\nTAB-1\t1\t10 %'
        self.assertEqual(self.check(self.order, text, use_prices=True)[0]['subtotal'], 135)
        self.assertEqual(self.paste(self.order, text, use_prices=True).price_subtotal, 135)
        result = self.check(self.order, 'Ref\tQty\tPrice\tDiscount\nTAB-1\t1\task us\t150', use_prices=True)[0]
        self.assertEqual((self.levels(result), result['subtotal']), (['warning', 'warning', 'info'], 150))

    def test_repeated_products(self):
        text = 'Ref\tQty\nTAB-1\t2\n00123\t1\nTAB-1\t3'
        self.assertEqual(self.paste(self.order, text).mapped('product_uom_qty'), [2, 1, 3])
        results = self.check(self.order, text, merge=True)
        self.assertEqual([result['type'] for result in results], ['product', 'product', 'merged'])
        lines = self.paste(self.order, text, merge=True)
        self.assertEqual(lines.mapped('product_uom_qty'), [5, 1])

    def test_description(self):
        line = self.paste(self.order, 'Ref\tQty\tName\tNotes\nTAB-1\t2\tx\tFor room 12')
        self.assertTrue(line.name.endswith("For room 12"))
        line = self.paste(self.order, 'Ref\tQty\tNotes\nTAB-1\t2\tUrgent, room 12')
        self.assertTrue(line.name.endswith("Urgent, room 12"))

    def test_order_of_the_lines(self):
        self.paste(self.order, 'Ref\tQty\nTAB-1\t2\n00123\t1')
        self.paste(self.order, 'Ref\tQty\nFloor lamp\t2')
        self.env.invalidate_all()
        self.assertEqual(self.order.order_line.product_id, self.table + self.chair + self.lamp)
        self.assertEqual(self.order.order_line.sorted().product_id, self.table + self.chair + self.lamp)

    def test_undo(self):
        self.paste(self.order, 'Ref\tQty\nTAB-1\t2')
        self.paste(self.order, 'Ref\tQty\n00123\t2\nFloor lamp\t1')
        self.assertEqual(self.order.myndaris_paste_count, 2)
        self.assertEqual(self.undo(self.order), 2)
        self.assertEqual(self.order.order_line.product_id, self.table)
        self.assertEqual(self.undo(self.order), 1)
        with self.assertRaises(UserError):
            self.undo(self.order)

    def test_undo_does_not_delete_the_paste_of_another_person(self):
        first = self.order.myndaris_paste_add(*self.read_rows(self.order, 'Ref\tQty\nTAB-1\t2'))['number']
        other = self.order.with_user(new_test_user(self.env, login='myndaris_paste_mate', groups='sales_team.group_sale_salesman_all_leads'))
        second = other.myndaris_paste_add(*self.read_rows(other, 'Ref\tQty\n00123\t2'))['number']
        with self.assertRaises(UserError):
            self.order.myndaris_paste_undo(first)
        self.assertEqual(self.order.order_line.product_id, self.table + self.chair)
        self.assertEqual(other.myndaris_paste_undo(second), 1)
        self.assertEqual(self.order.myndaris_paste_undo(first), 1)

    def test_duplicated_order_has_nothing_to_undo(self):
        self.paste(self.order, 'Ref\tQty\nTAB-1\t2')
        self.assertEqual(self.order.copy().myndaris_paste_count, 0)

    def test_confirmed_or_cancelled_orders(self):
        rows, options = self.read_rows(self.order, 'Ref\tQty\nTAB-1\t2')
        self.order.myndaris_paste_add(rows, options)
        self.order.action_confirm()
        for call in (
            lambda: self.order.myndaris_paste_add(rows, options),
            lambda: self.order.myndaris_paste_check(rows, options),
            lambda: self.undo(self.order),
            self.order.myndaris_paste_open,
        ):
            with self.assertRaises(UserError):
                call()
        self.assertEqual(len(self.order.myndaris_paste_copy()['rows']), 1)

    def test_copied_lines_can_be_pasted_back(self):
        variants = self.create_variants("Paste mug", ["White", "Black"])
        text = 'Ref\tName\tQty\tPrice\tNotes\n\tKitchen\t\t\t\n00123\t\t2,5\t33,10\tWith arms\n\tPaste mug (Black)\t4\t9\t'
        lines = self.paste(self.order, text, use_prices=True)
        copied = self.order.myndaris_paste_copy()
        other = self.order.copy({'order_line': False})
        new_lines = self.paste(other, '\n'.join('\t'.join(row) for row in [copied['header'], *copied['rows']]), use_prices=True)
        self.assertEqual(new_lines.mapped('display_type'), ['line_section', False, False])
        self.assertEqual(new_lines.product_id, self.chair + variants[1])
        for name in ('name', 'product_uom_qty', 'price_unit', 'price_subtotal'):
            self.assertEqual(new_lines.mapped(name), lines.mapped(name))

    def test_copied_sections_and_notes(self):
        self.env['product.product'].create({'name': "Delivery"})
        texts = [('line_section', "Phase1"), ('line_section', "Delivery"), ('line_note', "Short note"), ('line_note', "Line one\nline two")]
        self.order.write({'order_line': [
            *(Command.create({'display_type': kind, 'name': name}) for kind, name in texts),
            Command.create({'product_id': self.table.id, 'product_uom_qty': 2}),
        ]})
        copied = self.order.myndaris_paste_copy()
        table = '\n'.join('\t'.join(f'"{cell}"' if '\n' in cell else cell for cell in row) for row in [copied['header'], *copied['rows']])
        lines = self.paste(self.order.copy({'order_line': False}), table)
        self.assertEqual([(line.display_type, line.name) for line in lines if line.display_type], texts)
        self.assertEqual(lines[-1].product_id, self.table)

    def test_remembered_products_menu(self):
        self.check_menu('myndaris_paste_choice_menu_sale', self.salesman)
        self.check_menu('myndaris_paste_choice_menu_purchase', self.buyer)

    def test_remembered_products(self):
        rows, options = self.read_rows(self.order, 'Ref\tQty\nHOTEL 7\t2')
        self.assertEqual(self.order.myndaris_paste_check(rows, options)[0]['state'], 'problem')
        rows[0]['product_id'] = self.lamp.id
        self.order.myndaris_paste_add(rows, {**options, 'remember': True})
        result = self.check(self.order, 'Ref\tQty\nhotel 7\t5')[0]
        self.assertEqual((result['product']['id'], result['state']), (self.lamp.id, 'info'))
        other = self.order.copy({'partner_id': self.env['res.partner'].create({'name': "Another hotel"}).id})
        self.assertEqual(self.check(other, 'Ref\tQty\nhotel 7\t5')[0]['state'], 'problem')
        rows[0]['product_id'] = self.table.id
        self.order.myndaris_paste_add(rows, {**options, 'remember': True})
        choice = self.env['myndaris.paste.choice'].search([('partner_id', '=', self.partner.id)])
        self.assertEqual(choice.product_id, self.table)

    def test_new_products(self):
        text = 'Ref\tName\tQty\tPrice\nNEW-1\tGarden bench\t2\t85,00\nNEW-1\tGarden bench\t1\t85,00'
        rows, options = self.read_rows(self.order, text)
        self.assertFalse(self.order.myndaris_paste_check(rows, options)[0]['can_create'])
        rows = [{**row, 'create': True} for row in rows]
        with self.assertRaises(UserError):
            self.order.myndaris_paste_add(rows, options)
        manager = new_test_user(self.env, login='myndaris_paste_manager', groups='sales_team.group_sale_manager,product.group_product_manager')
        order = self.order.with_user(manager)
        self.assertEqual(order.myndaris_paste_check(rows, options)[0]['subtotal'], 170)
        self.assertEqual(order.myndaris_paste_add(rows, options)['created'], 1)
        product = order.order_line.product_id
        self.assertEqual((product.name, product.default_code, product.list_price), ("Garden bench", 'NEW-1', 85))
        self.assertEqual(order.order_line.mapped('price_unit'), [85, 85])
        rows, options = self.read_rows(order, '2 x TAB-1\n3 x 00123\n1 x Reading light\n1 x NEW-2')
        order.myndaris_paste_add([*rows[:2], *({**row, 'create': True} for row in rows[2:])], options)
        self.assertEqual(
            [(product.name, product.default_code) for product in order.order_line.product_id[-2:]], [("Reading light", False), ('NEW-2', 'NEW-2')])

    def test_products_of_another_company(self):
        company = self.env['res.company'].create({'name': "Paste company"})
        product = self.env['product.product'].create({'name': "Secret", 'default_code': 'SECRET', 'company_id': company.id})
        result = self.check(self.order, 'Ref\tQty\nSECRET\t4')[0]
        self.assertEqual((result['product'], result['candidates'], result['state']), (False, [], 'problem'))
        rows, options = self.read_rows(self.order, 'Ref\tQty\nSECRET\t4')
        rows[0]['product_id'] = product.id
        self.assertFalse(self.order.myndaris_paste_check(rows, options)[0]['product'])
        self.assertFalse(self.order.myndaris_paste_search("SECRET"))

    def test_users_without_access(self):
        rows, options = self.read_rows(self.order, 'Ref\tQty\nTAB-1\t4')
        other = new_test_user(self.env, login='myndaris_paste_other', groups='sales_team.group_sale_salesman')
        accountant = new_test_user(self.env, login='myndaris_paste_accountant', groups='account.group_account_invoice')
        self.assertTrue(self.order.myndaris_paste_allowed)
        self.assertFalse(self.order.with_user(accountant).myndaris_paste_allowed)
        for user in (self.buyer, other):
            order = self.order.with_user(user)
            for call in (
                lambda order=order: order.myndaris_paste_add(rows, options),
                lambda order=order: order.myndaris_paste_check(rows, options),
                lambda order=order: order.myndaris_paste_copy(),
            ):
                with self.assertRaises(AccessError):
                    call()

    def test_wrong_calls(self):
        for rows in (None, 'text', [1], [{}] * 1001):
            with self.assertRaises(UserError):
                self.order.myndaris_paste_check(rows)
        results = self.order.myndaris_paste_check([{'product_id': 'x', 'quantity': {'a': 1}, 'type': 'other', 'index': 'z', 'reference': 5}])
        self.assertEqual(len(results), 1)
        with self.assertRaises(UserError):
            self.order.myndaris_paste_read({'file': 'not base64!'})
        with self.assertRaises(UserError):
            self.order.myndaris_paste_read({'text': ' \n '})

    def test_file(self):
        content = base64.b64encode('ref;qty\n00123;4'.encode()).decode()
        table = self.order.myndaris_paste_read({'file': content, 'name': 'list.csv'})
        self.assertEqual((table['columns'], table['header'], table['rows'][1]), (['reference', 'quantity'], 0, ['00123', '4']))

    def test_columns_from_the_products(self):
        table = self.order.myndaris_paste_read({'text': '4\tOak chair\tTAB-1'})
        self.assertEqual(table['columns'], ['quantity', 'name', 'reference'])

    def test_search_with_fewer_words(self):
        self.assertEqual(self.order.myndaris_paste_search("oak chair from last year")[0]['id'], self.chair.id)

    def test_units(self):
        kilo, gram = self.env.ref('uom.product_uom_kgm'), self.env.ref('uom.product_uom_gram')
        self.salesman.groups_id += self.env.ref('uom.group_uom')
        self.lamp.write({'uom_id': kilo.id, 'uom_po_id': kilo.id})
        results = self.check(self.order, 'Name\tQty\tUnit\nFloor lamp\t2\tkgs.\nFloor lamp\t500\tg\nFloor lamp\t2\tpallet\nFloor lamp\t3 Kg\t')
        self.assertEqual([result['unit'] for result in results], [str(kilo.id), str(gram.id), '', str(kilo.id)])
        self.assertEqual(results[2]['state'], 'problem')
        self.assertAlmostEqual(results[1]['subtotal'], 30)
        rows, options = self.read_rows(self.order, 'Name\tQty\tUnit\nFloor lamp\t2\tpallet')
        rows[0]['unit_id'] = str(gram.id)
        self.order.myndaris_paste_add(rows, options)
        self.assertEqual(self.order.order_line.product_uom, gram)

    def test_packagings(self):
        self.salesman.groups_id += self.env.ref('product.group_stock_packaging')
        pack = self.env['product.packaging'].create({'name': "Box of 6", 'product_id': self.chair.id, 'qty': 6, 'sales': True})
        text = 'Ref\tQty\tUnit\tPrice\n00123\t2\tbox of 6\t180'
        result = self.check(self.order, text)[0]
        self.assertEqual((result['unit'], result['unit_price'], result['subtotal']), (f'pack-{pack.id}', 240, 480))
        line = self.paste(self.order, text, use_prices=True)
        self.assertEqual((line.product_packaging_id, line.product_packaging_qty, line.product_uom_qty), (pack, 2, 12))
        self.assertEqual((line.price_unit, line.price_subtotal), (30, 360))

    def test_many_lines(self):
        products = self.env['product.product'].create([{'name': f"Part {number}", 'default_code': f'PART-{number}'} for number in range(300)])
        text = 'Ref\tQty\n' + '\n'.join(f'PART-{number}\t{number + 1}' for number in range(300))
        lines = self.paste(self.order, text)
        self.assertEqual(lines.product_id, products)
        self.assertEqual(lines[-1].product_uom_qty, 300)
