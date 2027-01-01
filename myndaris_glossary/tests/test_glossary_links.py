from odoo.tests import BaseCase, tagged

from ..linker import TermLinker, build_index
from ..text_tools import get_alphabet, get_letter, split_list


@tagged('post_install', '-at_install')
class TestGlossaryLinks(BaseCase):

    def _link(self, content, phrases, class_name=None, **options):
        """ Return the content of the page with [brackets] around the linked texts. """
        linker = TermLinker(build_index(phrases), lambda key, text: f'[{key}:{text}]', **options)
        page = linker.link_page(f'<body><p>VAT</p><div id="wrap" class="a">{content}</div><p>VAT</p></body>', class_name)
        self.assertTrue(page.startswith('<body><p>VAT</p><div id="wrap" class="a">') and page.endswith('</div><p>VAT</p></body>'))
        return page[len('<body><p>VAT</p><div id="wrap" class="a">'):-len('</div><p>VAT</p></body>')]

    def test_first_appearance_of_each_term(self):
        phrases = [("value added tax", 1), ("VAT", 1), ("tax", 2)]
        self.assertEqual(
            self._link("<p>The VAT (value added tax) is a tax. Tax and VAT.</p>", phrases),
            "<p>The [1:VAT] (value added tax) is a [2:tax]. Tax and VAT.</p>")
        self.assertEqual(
            self._link("<p>Value\n   added tax</p><div><p>tax</p></div>", phrases),
            "<p>[1:Value\n   added tax]</p><div><p>[2:tax]</p></div>", "The longest name goes first")

    def test_only_whole_words(self):
        for text in ("taxi", "Syntax", "e-tax", "info@tax.com", "tax@example.com", "www.tax.com", "tax.com",
                     "https://example.com/tax", "example.com/tax", "#tax", "tax_rate", "taxé"):
            self.assertEqual(self._link(text, [("tax", 1)]), text)
        for text in ("(tax)", "tax.", "tax, yes", "“tax”", "tax/fee", "l'tax", "tax-free", "TAX", "3 tax"):
            self.assertIn(":", self._link(text, [("tax", 1)]), text)

    def test_acronyms_respect_the_capital_letters(self):
        self.assertEqual(self._link("Is it in IT?", [("IT", 1)]), "Is it in [1:IT]?")
        self.assertEqual(self._link("A GLOSSARY of words", [("glossary", 1)]), "A [1:GLOSSARY] of words")

    def test_symbols_and_accents(self):
        self.assertEqual(self._link("R&amp;D &amp; more", [("R&D", 1)]), "[1:R&D] &amp; more")
        self.assertEqual(self._link("C, C++ and .NET", [("C++", 1), (".NET", 2)]), "C, [1:C++] and [2:.NET]")
        self.assertEqual(self._link("La amortización", [("Amortización", 1)]), "La [1:amortización]")
        self.assertEqual(self._link("The buyer’s guide", [("buyer's guide", 1)]), "The [1:buyer’s guide]")
        self.assertEqual(self._link("a&nbsp;tax &lt;b&gt;", [("tax", 1)]), "a\xa0[1:tax] &lt;b&gt;")

    def test_excluded_elements(self):
        for content in (
            "<h2>tax <b>tax</b></h2>", "<a href='/x'>tax</a>", "<button>tax</button>", "<form><p>tax</p></form>",
            "<pre>tax</pre>", "<p><code>tax</code></p>", "<script>tax < 1</script>", "<style>tax</style>",
            "<svg><text>tax</text></svg>", "<!-- <p>tax</p> -->", '<img alt="tax"/>', '<p title="a > tax">a</p>',
            '<span class="h3">tax</span>', '<p class="lead display-3-fs">tax</p>', '<span class="btn btn-primary">tax</span>',
            '<div class="modal fade"><div><p>tax</p></div></div>', '<div role="tab">tax</div>',
            '<span aria-hidden="true">tax</span>', '<div class="o_not_editable"><div>a</div><div>tax</div></div>',
            "<table><tr><th>tax</th></tr></table>", "<textarea>tax</textarea>",
        ):
            self.assertEqual(self._link(content, [("tax", 1)]), content)
            self.assertEqual(self._link(content + "<p>tax</p>", [("tax", 1)]), content + "<p>[1:tax]</p>", content)

    def test_only_inside_a_class(self):
        content = '<div>tax</div><div class="a text"><div>a</div>tax</div><div>fee</div><p class="text">fee</p>'
        self.assertEqual(
            self._link(content, [("tax", 1), ("fee", 2)], class_name='text'),
            '<div>tax</div><div class="a text"><div>a</div>[1:tax]</div><div>fee</div><p class="text">[2:fee]</p>')

    def test_limits(self):
        phrases = [("one", 1), ("two", 2), ("three", 3)]
        self.assertEqual(self._link("one two three <b>one</b>", phrases, limit=2), "[1:one] [2:two] three <b>one</b>")
        self.assertEqual(self._link("one two", phrases, linked=[1]), "one [2:two]")

    def test_page_without_content(self):
        linker = TermLinker(build_index([("tax", 1)]), lambda key, text: '')
        for page in ("", "<p>tax</p>", '<div id="wrap"', '<html><div id="wrap"><p>nothing'):
            self.assertEqual(linker.link_page(page), page)

    def test_many_terms(self):
        """ The time does not depend on the number of terms: it would be minutes if all of them were compared. """
        phrases = [(f"word{number} of the glossary", number) for number in range(20000)]
        content = "<p>Some word15000 of the glossary, and other words.</p>" * 500
        self.assertIn("[15000:word15000 of the glossary]", self._link(content, phrases))

    def test_letters(self):
        names = {"Índice": 'I', "¿Qué?": 'Q', "ñame": 'Ñ', "3D": '0-9', "«Zeta»": 'Z', "Яблоко": 'Я', "+": '0-9', "ß": 'S'}
        for name, letter in names.items():
            self.assertEqual(get_letter(name), letter, name)
        alphabet = get_alphabet({'Ñ', '0-9', 'B'})
        self.assertEqual((len(alphabet), alphabet[:2], alphabet[14:17]), (28, ['0-9', 'A'], ['N', 'Ñ', 'O']))
        self.assertEqual(get_alphabet({'Я', 'А'}), ['А', 'Я'])

    def test_split_list(self):
        self.assertEqual(split_list(" VAT,  sales   tax;VAT\nIVA |x,"), ["VAT", "sales tax", "IVA", "x"])
        self.assertEqual(split_list(False), [])
