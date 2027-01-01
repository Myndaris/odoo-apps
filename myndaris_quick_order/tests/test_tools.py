from odoo.tests import BaseCase, tagged

from odoo.addons.myndaris_quick_order.tools import parse_lines, parse_quantity, read_quantity


@tagged('post_install', '-at_install')
class TestQuickOrderTools(BaseCase):

    def read(self, text, **language):
        answer = parse_lines(text, **language)
        return [(line['text'], line['quantity']) for line in answer['lines']], answer['left_out']

    def test_quantities_in_each_language(self):
        for text, english, spanish in (
            ('12', 12, 12), ('2,5', 2.5, 2.5), ('2.5', 2.5, 2.5), ('1.000', 1, 1000), ('1,000', 1000, 1),
            ('1.250,50', 1250.5, 1250.5), ('1,250.50', 1250.5, 1250.5), ('12.345.000', None, None),
            ('1.234.5', None, None), ('10 000', 10000, 10000), ("1'000", 1000, 1000), ('-3', -3, -3),
            ('ten', None, None), ('', None, None), ('.', None, None), ('10A', None, None), ('1e5', None, None),
        ):
            with self.subTest(text=text):
                self.assertEqual(parse_quantity(text), english)
                self.assertEqual(parse_quantity(text, decimal_point=',', thousands_sep='.'), spanish)

    def test_quantities_with_their_unit(self):
        for text, expected in (
            ('10', (10, False)), ('10 pcs', (10, False)), ('5uds.', (5, False)), ('1,200 Units', (1200, False)),
            ('3 boxes', (3, True)), ('2.5 kg', (2.5, True)), ('10A', (10, True)),
            # It almost always means one thousand, but the page is in a language that reads it as one.
            ('1.000', (1, True)), ('1.000 pcs', (1, True)), ('1,000', (1000, False)),
            ('ten', (None, False)), ('pcs 10', (None, False)), ('1e5', (None, False)), ('', (None, False)),
        ):
            with self.subTest(text=text):
                self.assertEqual(read_quantity(text), expected)
        self.assertEqual(read_quantity('1,000', ',', '.'), (1, True))
        self.assertEqual(read_quantity('1.000', ',', '.'), (1000, False))

    def test_separators_and_titles(self):
        expected = [('DESK-01', '10'), ('LAMP 22', '4')]
        for text in (
            'DESK-01\t10\nLAMP 22\t4',
            'DESK-01;10\r\nLAMP 22;4\r\n',
            '"DESK-01","10"\n"LAMP 22","4"',
            'Reference\tQuantity\nDESK-01\t10\n\nLAMP 22\t4\n',
            'Cantidad;Referencia\n10;DESK-01\n4;LAMP 22',
            '\ufeffRef.,Product,Units\nDESK-01,Oak desk,10\nLAMP 22,Lamp,4',
            'DESK-01;Oak desk;10\nLAMP 22;Lamp;4',
            'Artikelnr;Stk\nDESK-01;10\nLAMP 22;4',
            '10\tDESK-01\n4\tLAMP 22',
            # Without titles, the prices are not the quantities.
            'DESK-01;Oak desk;12.50;10\nLAMP 22;Lamp;7.00;4',
            'DESK-01;Oak desk;12;10\nLAMP 22;Lamp;7;4',
        ):
            with self.subTest(text=text):
                self.assertEqual(self.read(text), (expected, 0))

    def test_one_column(self):
        self.assertEqual(self.read('SKU\nDESK-01\nLAMP-22'), ([('DESK-01', 1), ('LAMP-22', 1)], 0))
        self.assertEqual(self.read('8400000000017\n8400000000024'), (
            [('8400000000017', 1), ('8400000000024', 1)], 0))
        self.assertEqual(self.read('Bolt, steel\nNut, brass'), ([('Bolt, steel', 1), ('Nut, brass', 1)], 0))

    def test_lines_without_quantity_are_left_out(self):
        self.assertEqual(self.read('A1;2\nA2;0\nA3;\nA4\n;7\nA5;many'), ([('A1', '2'), ('A5', 'many')], 3))

    def test_quantities_written_with_units(self):
        for text in ('A-1\t10 pcs\nA-2\t5 pcs', 'A-1,10 pcs\nA-2,5 pcs'):
            self.assertEqual(self.read(text), ([('A-1', '10 pcs'), ('A-2', '5 pcs')], 0))
        self.assertEqual(self.read('A-1\t3 boxes\nA-2\t2 boxes'), ([('A-1', '3 boxes'), ('A-2', '2 boxes')], 0))

    def test_the_first_line_does_not_disappear(self):
        self.assertEqual(self.read('A-1\t\nA-2\t5'), ([('A-2', '5')], 1))
        self.assertEqual(self.read('A-1\t10 pcs\nA-2\t5'), ([('A-1', '10 pcs'), ('A-2', '5')], 0))
        for text, title in (
            ('A-1\tten\nA-2\t5', {'text': 'A-1', 'quantity': 'ten'}),
            ('Artikelnr\tStk\nA-2\t5', {'text': 'Artikelnr', 'quantity': 'Stk'}),
            ('Reference\tStk\nA-2\t5', None),
        ):
            with self.subTest(text=text):
                answer = parse_lines(text)
                self.assertEqual(answer['title'], title)
                self.assertEqual(answer['lines'], [{'text': 'A-2', 'quantity': '5'}])

    def test_column_of_the_quantities(self):
        for text, has_quantities, doubtful_column in (
            ('A-1\t2\nA-2\t5', True, False), ('A-1\nA-2', True, False), ('A-1\tDesk\nA-2\tLamp', False, False),
            ('A-1\t12\t2\nA-2\t7\t5', True, 3), ('SKU\tPrice\tQty\nA-1\t12\t2', True, False),
        ):
            with self.subTest(text=text):
                answer = parse_lines(text)
                self.assertEqual(
                    (answer['has_quantities'], answer['doubtful_column']), (has_quantities, doubtful_column))

    def test_strange_lists(self):
        self.assertEqual(self.read(''), ([], 0))
        self.assertEqual(self.read('Reference;Quantity'), ([], 0))
        # The mark of the inches does not join the lines.
        self.assertEqual(self.read('"PIPE 3/4;10\nPIPE-1;5')[0][1], ('PIPE-1', '5'))
