from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged
from odoo.tools import BinaryBytes

from .common import GlossaryMixin


@tagged('post_install', '-at_install')
class TestGlossaryImport(GlossaryMixin, TransactionCase):

    def _import(self, content, encoding='utf-8', **values):
        content = content.encode(encoding) if isinstance(content, str) else content
        wizard = self.env['myndaris.glossary.import'].create({'file': self._make_file(content), **values})
        wizard.action_import()
        return wizard

    def _make_file(self, content):
        return BinaryBytes(content)

    def _find(self, name):
        return self.env['myndaris.glossary.term'].search([('name', '=', name)])

    def test_import(self):
        wizard = self._import(
            'Term,Definition,Synonyms,Category,Related,Text\n'
            'Budget,"Plan of what you will spend, by month.","plan; forecast","Finance, Planning","Cash flow, Loan, Nothing",'
            '"First line\nSecond <line"\n'
            'Loan,Money that you give back.,,,,<p>Some <b>bold</b><script>alert(1)</script></p>\n'
            ',Without a term,,,,\n'
            '\n'
            'VALUE ADDED TAX,New definition.,,,,\n', publish=True)
        self.assertEqual((wizard.created_count, wizard.updated_count, wizard.is_done), (2, 1, True))
        budget, loan = self._find("Budget"), self._find("Loan")
        self.assertTrue(budget.is_published)
        self.assertEqual(budget.definition, "Plan of what you will spend, by month.")
        self.assertEqual(budget.synonyms, "plan, forecast")
        self.assertEqual(budget.category_ids.mapped('name'), ["Finance", "Planning"])
        self.assertIn(self.finance, budget.category_ids, "The category that exists is used")
        self.assertEqual(budget.related_ids, self.cash | loan)
        self.assertIn("Second &lt;line", budget.description)
        self.assertIn("<b>bold</b>", loan.description)
        self.assertNotIn("script", loan.description)
        self.assertEqual((self.vat.definition, self.vat.synonyms), ("New definition.", "VAT, sales tax"))
        self.assertIn("Row 4", wizard.notes)
        self.assertIn("Nothing", wizard.notes)

    def test_files_of_spreadsheets(self):
        """ In Spanish, a spreadsheet separates with semicolons and may not use UTF-8. """
        for number, encoding in enumerate(('utf-8-sig', 'cp1252', 'utf-16')):
            wizard = self._import(
                f'Término;Definición corta;Sinónimos\r\nAmortización {number};Devolución, poco a poco.;pago\r\n', encoding)
            self.assertEqual(wizard.created_count, 1, encoding)
            self.assertEqual(self._find(f"Amortización {number}").definition, "Devolución, poco a poco.")
            self.assertFalse(self._find(f"Amortización {number}").is_published)

    def test_keep_the_existing_terms(self):
        wizard = self._import('term,definition\nCash flow,Changed\n', update_existing=False)
        self.assertEqual((wizard.created_count, wizard.updated_count), (0, 0))
        self.assertEqual(self.cash.definition, "Money that comes in and goes out.")
        self.assertIn("Cash flow", wizard.notes)

    def test_translations(self):
        spanish = self.env['res.lang']._activate_lang('es_ES')
        self._import(
            'original;term;definition;synonyms\nCash flow;Flujo de caja;Dinero que entra y sale.;tesorería\nUnknown;Nada;Nada;\n',
            lang_id=spanish.id)
        self.assertEqual(self.cash.name, "Cash flow")
        self.assertFalse(self.cash.synonyms)
        translated = self.cash.with_context(lang='es_ES')
        self.assertEqual(
            (translated.name, translated.definition, translated.synonyms),
            ("Flujo de caja", "Dinero que entra y sale.", "tesorería"))
        self.assertFalse(self._find("Nada"))

    def test_import_for_one_website(self):
        """ The terms of all the websites do not change when the file is for one of them. """
        website = self.env['website'].create({'name': "Second website"})
        spanish = self.env['res.lang']._activate_lang('es_ES')
        self.cash.website_id = website
        wizard = self._import(
            'term,definition,related\n'
            'Cash flow,Only for the second.,\n'
            'Tax base,Only for the second.,\n'
            'Loan,Money that you give back.,Tax base\n', website_id=website.id, publish=True)
        self.assertEqual((wizard.created_count, wizard.updated_count), (1, 1))
        self.assertEqual(self.cash.definition, "Only for the second.")
        self.assertEqual(self.base.definition, "Amount on which a tax is calculated.")
        self.assertIn('Row 3: "Tax base"', wizard.notes)
        loan = self._find("Loan")
        self.assertEqual((loan.website_id, loan.related_ids, loan.is_published), (website, self.base, True))
        wizard = self._import(
            'original,term,definition\nCash flow,Flujo de caja,Dinero.\nTax base,Base imponible,Importe.\n',
            website_id=website.id, lang_id=spanish.id)
        self.assertEqual(wizard.updated_count, 1)
        self.assertEqual(self.cash.with_context(lang='es_ES').name, "Flujo de caja")
        self.assertEqual(self.base.with_context(lang='es_ES').name, "Tax base")
        self.assertIn('Row 3: "Tax base"', wizard.notes)

    def test_wrong_files(self):
        for content in (b'', b'name,price\nA,1\n', b'PK\x03\x04 spreadsheet', b'\n\n'):
            with self.subTest(content=content), self.assertRaises(UserError):
                self._import(content)

    def test_only_designers(self):
        employee = new_test_user(self.env, 'glossary_employee', groups='base.group_user')
        with self.assertRaises(AccessError):
            self.env['myndaris.glossary.import'].with_user(employee).create({})
