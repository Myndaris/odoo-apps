import io

from odoo.tests import BaseCase, tagged

from ..tools import paste_table
from ..tools.paste_table import (
    PasteError, find_decimal, find_header, find_separator, guess_columns, is_code, is_total, parse_number, read_file, read_text,
)


@tagged('post_install', '-at_install')
class TestPasteTable(BaseCase):

    def test_numbers(self):
        for text, decimal, expected in (
            ('1.234,56', '.', 1234.56), ('1,234.56', ',', 1234.56), ('1 234,56', '.', 1234.56), ("1'234.5", '.', 1234.5),
            ('1\u00a0234,5', '.', 1234.5), ('12,5', '.', 12.5), ('0,125', '.', 0.125), ('.5', ',', 0.5), ('1.234.567', '.', 1234567),
            ('€ 1.200,00', '.', 1200), ('-€5.20', '.', -5.2), ('(5)', '.', -5), ('5-', '.', -5), ('15 %', '.', 15), ('1.5E+3', '.', 1500),
            ('1.234', '.', 1.234), ('1.234', ',', 1234), ('1,234', '.', 1234), ('1,234', ',', 1.234),
            ('12,-', '.', 12), ('5.-', '.', 5), ('€ 12,–', '.', 12), ('1.234,-', '.', 1234),
        ):
            with self.subTest(text=text, decimal=decimal):
                self.assertAlmostEqual(parse_number(text, decimal)[0], expected)

    def test_texts_that_are_not_numbers(self):
        for text in ('', 'abc', '12/05/2026', '5 x 3', '1.23.4', '1,2,3'):
            with self.subTest(text=text):
                self.assertIsNone(parse_number(text)[0])

    def test_doubtful_numbers(self):
        self.assertTrue(parse_number('1.234')[1])
        self.assertFalse(parse_number('1.23')[1])
        self.assertEqual(find_decimal(['1.234', '12,50']), ',')
        self.assertEqual(find_decimal(['1,234,567']), '.')
        self.assertIsNone(find_decimal(['1.234', '5']))

    def test_cells_of_a_spreadsheet(self):
        rows, separator = read_text('Ref\tName\tQty\r\n00123\t"Chair ""A""\nwhite"\t4\r\n\t\t\r\nT-1\t1/2" pipe\t"5\r\n')
        self.assertEqual(separator, 'tab')
        self.assertEqual(rows, [['Ref', 'Name', 'Qty'], ['00123', 'Chair "A"\nwhite', '4'], ['T-1', '1/2" pipe', '"5']])

    def test_separators(self):
        self.assertEqual(find_separator('A;1\nB;2'), 'semicolon')
        self.assertEqual(find_separator('CH-1   White chair  4\nCH-2   Table  1'), 'spaces')
        self.assertEqual(find_separator('CH-1,Chair,4\nCH-2,Table,1'), 'comma')
        self.assertEqual(find_separator('Screw 5,5 mm\nScrew 6,5 mm'), 'none')

    def test_lines_of_an_email(self):
        rows, separator = read_text('- 10 x CH-1\n- CH-2 x 4,\n- TAB-1: 3\n- 2 office chairs\n- 00123 x 4')
        self.assertEqual(rows, [['CH-1', '10'], ['CH-2', '4'], ['TAB-1', '3'], ['office chairs', '2'], ['00123', '4']])
        self.assertEqual(separator, 'email')

    def test_email_with_greeting(self):
        text = 'Hello,\nplease send us:\n10 x CH-1\n2 x Lamp\nThanks\nJohn'
        rows, separator = read_text(text)
        self.assertEqual((rows[2], rows[3], rows[5], separator), (['CH-1', '10'], ['Lamp', '2'], ['John', ''], 'email'))
        self.assertEqual(read_text(text, 'none')[0][2], ['10 x CH-1'])

    def test_sizes_are_not_quantities(self):
        for text in ('Table 160 x 80\nOak chair\nFloor lamp', 'Screw 5 x 40\nScrew 6 x 50'):
            with self.subTest(text=text):
                rows, separator = read_text(text)
                self.assertEqual((rows, separator), ([[line] for line in text.split('\n')], 'none'))
        self.assertEqual(read_text('10 x Screw 5 x 40')[0], [['Screw 5 x 40', '10']])

    def test_hidden_characters(self):
        rows, _separator = read_text('\ufeffCH-1\u00a0\t\u200b4\nCH\u00ad-2\t5')
        self.assertEqual(rows, [['CH-1', '4'], ['CH-2', '5']])

    def test_titles(self):
        rows, _separator = read_text('Hotel order\t\t\t\t\nRef.\tDescripción\tCantidad\tPrecio unit. (€)\tImporte\nA\tb\t1\t2\t2')
        self.assertEqual(find_header(rows), (1, ['reference', 'name', 'quantity', 'price', 'ignore']))
        self.assertEqual(find_header([['CH-1', 'White chair', '4']]), (-1, []))
        self.assertEqual(find_header([['EAN 13', 'Qty'], ['8400000000017', '2']]), (0, ['barcode', 'quantity']))

    def test_products_that_look_like_titles(self):
        for text in (
            'Lapiz HB\t10\tUnidades\nGoma\t20\tUnidades\nBloc de notas\t5\tUnidades\nOak chair\t3\tUnidades',
            'Sticky note\t5\tUnits\nOak chair\t2\tUnits', 'Barcode scanner\t2\tUnits\nOak chair\t2\tUnits',
            'Oak chair\tUnits\nSticky note\tUnits', 'Oak chair\nSticky note',
        ):
            with self.subTest(text=text):
                self.assertEqual(find_header(read_text(text)[0]), (-1, []))
        rows = [['Sticky note', 'Units'], ['Oak chair', 'Units']]
        self.assertEqual(find_header(rows, has_products=lambda texts: 'Sticky note' in texts), (-1, []))
        rows, _separator = read_text('Lapiz HB\t10\tUnidades\nBloc de notas\t5\tUnidades')
        self.assertEqual(guess_columns(rows, known_units={'unidades'}), ['name', 'quantity', 'unit'])

    def test_notes_are_not_the_name(self):
        self.assertEqual(find_header([['Ref', 'Qty', 'Notes']])[1], ['reference', 'quantity', 'description'])
        self.assertEqual(find_header([['Remarks', 'Qty', 'Description']])[1], ['description', 'quantity', 'name'])

    def test_totals_and_codes(self):
        for text in ('Total', 'TOTAL: 4.560,00 €', 'IVA 21 %', 'Base imponible', 'Sub-total', 'Total sin IVA'):
            self.assertTrue(is_total(text), text)
        for text in ('Total Quartz 9000 5W40', 'IVA stamp', 'Base', 'Taxi sign'):
            self.assertFalse(is_total(text), text)
        for text in ('CH-01', 'GOMA', '00123', 'AB 12'):
            self.assertTrue(is_code(text), text)
        for text in ('Reception', 'Meeting room', 'Desk lamp 40 cm'):
            self.assertFalse(is_code(text), text)

    def test_columns_without_titles(self):
        rows, _separator = read_text('CH-01\tWhite chair\t4\t12,50 €\t50,00 €\nCH-02\tBlack chair\t2\t10,00 €\t20,00 €')
        self.assertEqual(guess_columns(rows), ['reference', 'name', 'quantity', 'price', 'ignore'])
        rows, _separator = read_text('3\t00123\n12\t00124')
        self.assertEqual(guess_columns(rows), ['quantity', 'reference'])
        self.assertEqual(guess_columns([['5', '7'], ['9', '1']], known_products={'7', '1'}), ['quantity', 'reference'])
        rows, _separator = read_text('1\tCH-01\tOak chair\t5\n2\t\tLamp\t7\n3\t\tSofa\t2')
        self.assertEqual(guess_columns(rows), ['ignore', 'reference', 'name', 'quantity'])
        rows, _separator = read_text('1\tOak chair\t12,50\n2\tLamp\t8,20\n3\tSofa\t90,10')
        self.assertEqual(guess_columns(rows), ['quantity', 'name', 'price'])

    def test_limits(self):
        with self.assertRaises(PasteError):
            read_text('A\t1\n' * (paste_table.MAX_ROWS + 1))
        with self.assertRaises(PasteError):
            read_text('a' * (paste_table.MAX_TEXT + 1))
        with self.assertRaises(PasteError):
            read_file(b'\xd0\xcf\x11\xe0 old file', 'list.xls')
        with self.assertRaises(PasteError):
            read_file(b'PK\x03\x04 damaged', 'list.xlsx')

    def test_csv_file(self):
        rows, separator, _sheets, _sheet = read_file('Código;Cantidad\n00123;1,5\nÑ-1;2'.encode('cp1252'), 'list.csv')
        self.assertEqual((rows[0][0], rows[1], rows[2][0], separator), ('Código', ['00123', '1,5'], 'Ñ-1', 'semicolon'))

    def test_xlsx_file(self):
        from openpyxl import Workbook  # noqa: PLC0415
        book = Workbook()
        sheet = book.active
        sheet.title = "Order"
        sheet.append(["Ref", "EAN", "Qty", "Discount"])
        sheet.append([123, 8400000000017, 2.5, 0.1])
        sheet['A2'].number_format = '00000'
        sheet['D2'].number_format = '0%'
        book.create_sheet("Other").append(["Nothing"])
        content = io.BytesIO()
        book.save(content)
        rows, _separator, sheets, number = read_file(content.getvalue(), 'list.xlsx')
        self.assertEqual(rows[1], ['00123', '8400000000017', '2.5', '10%'])
        self.assertEqual((sheets, number), (["Order", "Other"], 0))
        self.assertEqual(read_file(content.getvalue(), 'list.xlsx', sheet=1)[0], [["Nothing"]])
