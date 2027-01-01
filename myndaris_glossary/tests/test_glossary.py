from psycopg2 import IntegrityError

from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger

from odoo.addons.myndaris_glossary import uninstall_hook

from .common import GlossaryMixin


@tagged('post_install', '-at_install')
class TestGlossary(GlossaryMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env['website'].search([], limit=1, order='id')

    def _get_names(self, website=None):
        return [entry['name'] for entry in (website or self.website)._get_myndaris_glossary()]

    def test_visitors_see_the_published_terms_in_order(self):
        self._create_term("Índice", "An index.")
        self._create_term("3D secure", "A way to pay.")
        self.assertEqual(self._get_names(), ["3D secure", "Cash flow", "Índice", "Tax base", "Value added tax"])

    def test_changes_are_seen_at_once(self):
        self.assertIn("Cash flow", self._get_names())
        self.cash.name = "Money flow"
        self.assertIn("Money flow", self._get_names())
        self.assertIn(f'/glossary/money-flow-{self.cash.id}', [entry['url'] for entry in self.website._get_myndaris_glossary()])
        self.cash.active = False
        self.assertFalse(self.cash.is_published)
        self.assertNotIn("Money flow", self._get_names())
        self.draft.action_publish()
        self.assertIn("Secret ratio", self._get_names())
        self.draft.action_unpublish()
        self.assertNotIn("Secret ratio", self._get_names())
        self.vat.unlink()
        self.assertEqual(self._get_names(), ["Tax base"])

    def test_each_website_has_its_terms(self):
        other = self.env['website'].create({'name': "Second website"})
        self.cash.website_id = other
        self.assertNotIn("Cash flow", self._get_names())
        self.assertIn("Cash flow", self._get_names(other))

    def test_search(self):
        entries = self.website._get_myndaris_glossary()

        def search(text):
            return [entry['name'] for entry in self.website._search_myndaris_glossary(entries, text)]

        self.assertEqual(search("tax"), ["Tax base", "Value added tax"], "First those that start with it")
        self.assertEqual(search("VÁT"), ["Value added tax"], "Synonyms, without accents")
        self.assertEqual(search("calculated base"), ["Tax base"], "Words of the definition")
        self.assertEqual(search("nothing"), [])

    def test_repeated_names(self):
        self.assertFalse(self.cash.repeated_names)
        self.cash.synonyms = "liquidity, vat"
        self.assertEqual(self.cash.repeated_names, "vat")
        self.cash.website_id = self.env['website'].create({'name': "Second website"})
        self.base.write({'synonyms': "Liquidity", 'website_id': self.website.id})
        self.assertFalse(self.base.repeated_names, "They are not in the same website")

    def test_translations(self):
        self.env['res.lang']._activate_lang('es_ES')
        self.vat.with_context(lang='es_ES').write({
            'name': "Impuesto sobre el valor añadido", 'definition': "Impuesto que se suma al precio.", 'synonyms': "IVA"})
        entry = next(
            entry for entry in self.website.with_context(lang='es_ES')._get_myndaris_glossary() if entry['id'] == self.vat.id)
        self.assertEqual((entry['name'], entry['letter'], entry['names'][1]), ("Impuesto sobre el valor añadido", 'I', "IVA"))
        self.assertTrue(entry['url'].startswith('/glossary/impuesto-sobre-el-valor-añadido-'))
        self.assertIn("Value added tax", self._get_names())

    def test_access_rights(self):
        public = self.env.ref('base.public_user')
        portal = new_test_user(self.env, 'glossary_portal', groups='base.group_portal')
        employee = new_test_user(self.env, 'glossary_employee', groups='base.group_user')
        designer = new_test_user(self.env, 'glossary_designer', groups='base.group_user,website.group_website_designer')
        hidden = self.env['myndaris.glossary.category'].create({'name': "Hidden", 'term_ids': [(6, 0, self.draft.ids)]})
        for user in (public, portal):
            self.assertEqual(self.cash.with_user(user).name, "Cash flow")
            self.assertEqual(self.finance.with_user(user).name, "Finance")
            for record in (self.draft, hidden):
                with self.assertRaises(AccessError):
                    record.with_user(user).read(['name'])
        self.assertEqual(hidden.with_user(employee).name, "Hidden")
        for user in (public, portal, employee):
            with self.assertRaises(AccessError):
                self.cash.with_user(user).write({'name': "Hacked"})
            with self.assertRaises(AccessError):
                self.env['myndaris.glossary.category'].with_user(user).create({'name': "Hacked"})
        self.draft.with_user(designer).action_publish()
        self.assertTrue(self.draft.is_published)
        self.env['myndaris.glossary.term'].with_user(designer).create({'name': "Yield", 'definition': "What it gives."})

    def test_other_companies(self):
        company = self.env['res.company'].create({'name': "Other company"})
        website = self.env['website'].create({'name': "Other website", 'company_id': company.id})
        self.cash.website_id = website
        designer = new_test_user(self.env, 'glossary_designer', groups='base.group_user,website.group_website_designer')
        with self.assertRaises(AccessError):
            self.cash.with_user(designer).write({'name': "Hacked"})
        with self.assertRaises(AccessError):
            self.cash.with_user(designer).read(['name'])
        self.base.with_user(designer).write({'name': "Taxable amount"})

    def test_search_of_the_website(self):
        details = self.website._search_get_details('all', 'name asc', {
            'displayDescription': True, 'displayDetail': False, 'displayExtraLink': False, 'displayExtraDetail': False,
            'displayImage': False, 'allowFuzzy': False,
            'display_currency': self.env.company.currency_id})  # the online shop, if it is installed, needs it
        detail = next(detail for detail in details if detail['model'] == 'myndaris.glossary.term')
        count, results = self.website._search_exact([detail], "sales tax", 0, 10, 'name asc')
        self.assertEqual((count, results[0]['results']), (1, self.vat))

    def test_settings(self):
        settings = self.env['res.config.settings'].create({'website_id': self.website.id})
        self.assertEqual(settings.myndaris_glossary_max_links, 15)
        self.assertEqual(settings.myndaris_glossary_has_blog, 'blog.post' in self.env)
        self.assertEqual(
            settings.myndaris_glossary_has_shop,
            'product.template' in self.env and 'website_description' in self.env['product.template']._fields)
        settings.myndaris_glossary_link_pages = False
        self.assertFalse(self.website.myndaris_glossary_link_pages)

    def test_negative_limit(self):
        with mute_logger('odoo.sql_db'), self.assertRaises(IntegrityError):
            self.website.myndaris_glossary_max_links = -1
            self.env.flush_all()

    def test_uninstall_removes_the_menus(self):
        menus = self.env['website.menu'].search([('url', '=', '/glossary')])
        self.assertTrue(menus)
        page = self.env['website.page'].create({
            'name': "Our own glossary", 'url': '/glossary', 'type': 'qweb', 'key': 'website.own_glossary',
            'website_id': self.website.id, 'arch': '<t t-name="website.own_glossary"><div>Ours</div></t>'})
        own_menu = self.env['website.menu'].create({
            'name': "Our own glossary", 'url': '/glossary', 'page_id': page.id, 'website_id': self.website.id,
            'parent_id': self.website.menu_id.id})
        uninstall_hook(self.env)
        self.assertFalse(menus.exists())
        self.assertTrue(own_menu.exists(), "The company made this menu for its page")
        self.assertEqual((own_menu.url, page.url), ('/glossary', '/glossary'))
