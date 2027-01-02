import re

from odoo import Command
from odoo.tests import TransactionCase, new_test_user


class PasteLinesCase(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env['res.partner'].create({'name': "Blue Lake Hotel"})
        cls.chair, cls.table, cls.lamp, cls.sofa = cls.env['product.product'].create([
            {'name': "Oak chair", 'default_code': '00123', 'list_price': 40, 'standard_price': 20, 'taxes_id': False, 'supplier_taxes_id': False},
            {'name': "Oak table", 'default_code': 'TAB-1', 'barcode': '8400000000017', 'list_price': 150, 'standard_price': 90,
             'taxes_id': False, 'supplier_taxes_id': False},
            {'name': "Floor lamp", 'list_price': 60, 'standard_price': 30, 'taxes_id': False, 'supplier_taxes_id': False},
            {'name': "Old sofa", 'default_code': 'SOF-1', 'list_price': 300, 'active': False},
        ])
        cls.salesman = new_test_user(cls.env, login='myndaris_paste_salesman', groups='sales_team.group_sale_salesman_all_leads')
        cls.buyer = new_test_user(cls.env, login='myndaris_paste_buyer', groups='purchase.group_purchase_user')

    @classmethod
    def create_variants(cls, name, values):
        """Product with a variant for each colour."""
        attribute = cls.env['product.attribute'].create({
            'name': "Paste colour", 'value_ids': [Command.create({'name': value}) for value in values]})
        return cls.env['product.template'].create({
            'name': name, 'list_price': 10, 'taxes_id': False,
            'attribute_line_ids': [Command.create({'attribute_id': attribute.id, 'value_ids': [Command.set(attribute.value_ids.ids)]})],
        }).product_variant_ids

    def read_rows(self, order, text, **options):
        """Rows that the window would send after pasting a text, and the options."""
        table = order.myndaris_paste_read({'text': text})
        rows = []
        for index, cells in enumerate(table['rows']):
            if index > table['header']:
                rows.append({'index': index, **{kind: cell for kind, cell in zip(table['columns'], cells, strict=True) if kind != 'ignore'}})
        return rows, {
            'decimal': table['decimal'], 'is_certain': table['is_certain'], 'is_email': table['separator'] == 'email', 'is_copied': table['is_copied'],
            'has_quantities': any(re.search('[1-9]', row.get('quantity', '')) for row in rows), **options}

    def check(self, order, text, **options):
        return order.myndaris_paste_check(*self.read_rows(order, text, **options))

    def paste(self, order, text, **options):
        before = order.order_line
        order.myndaris_paste_add(*self.read_rows(order, text, **options))
        return order.order_line - before

    def undo(self, order):
        return order.myndaris_paste_undo(order.myndaris_paste_last)

    def check_menu(self, name, user):
        """The user can reach a menu: its parents are also visible."""
        menu = self.env.ref(f'myndaris_paste_lines.{name}')
        visible = self.env['ir.ui.menu'].with_user(user)._visible_menu_ids()
        while menu:
            self.assertIn(menu.id, visible)
            menu = menu.parent_id

    def levels(self, result):
        return [message['level'] for message in result['messages']]
