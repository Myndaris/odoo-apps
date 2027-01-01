from lxml import html

from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from odoo.addons.myndaris_qr_report.tests.common import QrReportCommon


@tagged('post_install', '-at_install')
class TestLabels(QrReportCommon):

    def wizard(self, **values):
        return self.env['myndaris.qr.label.wizard'].with_user(self.manager).create(
            {'point_ids': [(6, 0, self.point.ids)], **values})

    def render(self, wizard, report='myndaris_qr_report.report_labels'):
        return self.env['ir.actions.report']._render_qweb_html(report, wizard.ids)[0].decode()

    def test_positions(self):
        pages = self.wizard(size='small', copies=24, used_labels=2)._get_pages()
        self.assertEqual([len(page) for page in pages], [22, 2])
        first, last = pages[0][0], pages[0][-1]
        self.assertEqual((first['left'], first['top']), (140, 0), "Third label of the first row")
        self.assertEqual((last['left'], last['top']), (140, 259))

    def test_print(self):
        for size in ('small', 'large', 'poster', 'sticker'):
            with self.subTest(size=size):
                wizard = self.wizard(size=size, title="Broken?")
                action = wizard.action_print()
                text = self.render(wizard, action['report_name'])
                self.assertIn("Coffee machine, 2nd floor", text)
                self.assertIn("Broken?", text)
                self.assertNotIn("SN-SECRET-77", text)
        self.assertEqual(self.point.printed_url, self.point.url)
        self.assertTrue(self.point.printed_on)
        self.assertFalse(self.point.needs_reprint)
        self.point.action_new_code()
        self.assertTrue(self.point.needs_reprint)

    def test_language_of_the_place(self):
        self.env['res.lang']._activate_lang('es_ES')
        self.point.with_context(lang='es_ES').name = "Cafetera"
        self.point.lang = 'es_ES'
        label = self.wizard()._get_pages()[0][0]
        self.assertEqual(label['name'], "Cafetera")

    def test_long_titles(self):
        for title, is_long in (("Broken?", False), ("Report a problem with this machine", True)):
            page = html.fromstring(self.render(self.wizard(size='sticker', title=title)))
            label = page.xpath('//div[contains(@class, "o_qr_label")]/@class')[0]
            self.assertEqual('o_long_title' in label, is_long, title)
        for values in ({'title': "x" * 46}, {'text': "x" * 71}):
            with self.subTest(values=values), self.assertRaises(ValidationError):
                self.wizard(**values)

    def test_wrong_numbers(self):
        for values in ({'copies': 0}, {'size': 'large', 'used_labels': 8}, {'used_labels': -1}):
            with self.subTest(values=values), self.assertRaises(ValidationError):
                self.wizard(**values)
        with self.assertRaises(UserError):
            self.wizard(copies=1001).action_print()
