import json

from lxml import html

from odoo.tests import HttpCase, new_test_user, tagged

from .common import GlossaryMixin


@tagged('post_install', '-at_install')
class TestGlossaryPages(GlossaryMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.websites = cls.env['website'].search([])
        cls.page = cls.env['website.page'].create({
            'name': "Prices", 'url': '/glossary-test-prices', 'type': 'qweb', 'key': 'website.glossary_test_prices',
            'is_published': True, 'website_id': False,
            'arch': """<t t-name="website.glossary_test_prices"><t t-call="website.layout"><div id="wrap">
                <h1>VAT and cash flow</h1><p>The VAT is included &amp; the <a href="/x">cash flow</a> too.</p>
                <p>Cash flow, VAT and <b>secret ratio</b>.</p></div></t></t>""",
        })
        cls.arch = cls.page.arch

    def _get(self, url, status=200):
        response = self.url_open(url, timeout=60)
        self.assertEqual(response.status_code, status, url)
        return html.fromstring(response.content)

    def _find(self, page, class_name):
        return page.xpath('//*[contains(concat(" ", normalize-space(@class), " "), " %s ")]' % class_name)

    def _get_links(self, url):
        return [link.text for link in self._find(self._get(url), 'o_myndaris_glossary_link')]

    def _get_entries(self, page):
        return [entry.xpath('.//h3/a')[0].text for entry in self._find(page, 'o_myndaris_glossary_entry')]

    def _get_data(self, page):
        """ Return the data for search engines of this module, by type. """
        data = [json.loads(script.text) for script in page.xpath('//div[@id="wrap"]//script[@type="application/ld+json"]')]
        return {item['@type']: item for block in data for item in block['@graph']}

    def test_index(self):
        page = self._get('/glossary')
        self.assertEqual(self._get_entries(page), ["Cash flow", "Tax base", "Value added tax"])
        letters = self._find(page, 'o_myndaris_glossary_letters')[0]
        self.assertEqual(
            [(link.text, link.get('href')) for link in letters.xpath('a')],
            [('C', '#glossary-C'), ('T', '#glossary-T'), ('V', '#glossary-V')])
        self.assertEqual(len(letters.xpath('span')), 23)
        self.assertTrue(page.xpath('//*[@id="glossary-T"]'))
        self.assertIn("Glossary from A to Z", page.xpath('//title')[0].text)
        self.assertIn("Cash flow, Tax base, Value added tax", page.xpath('//meta[@name="description"]/@content')[0])
        data = self._get_data(page)['DefinedTermSet']
        self.assertEqual([item['name'] for item in data['hasDefinedTerm']], ["Cash flow", "Tax base", "Value added tax"])

    def test_search(self):
        page = self._get('/glossary?search=sales')
        self.assertEqual(self._get_entries(page), ["Value added tax"])
        self.assertEqual(page.xpath('//form[contains(@class, "o_myndaris_glossary_search")]//input')[0].get('value'), "sales")
        self.assertTrue(self._find(self._get('/glossary?search=zzz'), 'o_myndaris_glossary_none'))
        self._get('/glossary?search=%3Cscript%3Ealert(1)%3C/script%3E&letter=%27&only_results=')
        results = self.url_open('/glossary?search=tax&only_results=1', timeout=60)
        self.assertNotIn('<html', results.text)
        self.assertEqual(results.headers['X-Robots-Tag'], 'noindex')
        self.assertEqual(self._get_entries(html.fromstring(f'<div>{results.text}</div>')), ["Tax base", "Value added tax"])

    def test_category(self):
        slug = self.env['ir.http']._slug(self.taxes)
        page = self._get(f'/glossary/category/{slug}')
        self.assertEqual(self._get_entries(page), ["Tax base", "Value added tax"])
        self.assertEqual(page.xpath('//meta[@name="description"]/@content'), ["What you pay and why."])
        self.assertTrue(self._find(self._get(f'/glossary/category/{slug}?search=cash'), 'o_myndaris_glossary_none'))
        for value in ('x', self.taxes.id):  # It is not a parameter of the index.
            self.assertEqual(len(self._get_entries(self._get(f'/glossary?category={value}'))), 3)

    def test_categories_without_visible_terms(self):
        """ Visitors do not see the name of a category before its terms are published in the website. """
        hidden = self.env['myndaris.glossary.category'].create({
            'name': "Unreleased product line", 'term_ids': [(6, 0, self.draft.ids)]})
        self.cash.website_id = self.env['website'].create({'name': "Second website"})
        hidden_url, finance_url = (
            f"/glossary/category/{self.env['ir.http']._slug(category)}" for category in (hidden, self.finance))
        self._get(hidden_url, 404)
        self._get(finance_url, 404)
        response = self.url_open(f'/glossary/category/{hidden.id}', timeout=60, allow_redirects=False)
        self.assertEqual(response.status_code, 404)
        new_test_user(self.env, 'glossary_designer', groups='base.group_user,website.group_website_designer')
        self.authenticate('glossary_designer', 'glossary_designer')
        self.assertEqual(self._get_entries(self._get(hidden_url)), ["Secret ratio"])
        self._get(finance_url)

    def test_too_many_results(self):
        self.patch(self.env.registry['website'], '_get_myndaris_glossary', lambda website: [
            {**self.vat._get_entry(), 'name': f"VAT {number}"} for number in range(150)])
        page = self._get('/glossary?search=vat')
        self.assertEqual(len(self._get_entries(page)), 100)
        text = self._find(page, 'o_myndaris_glossary_count')[0].text_content()
        self.assertIn('150 terms for "vat"', text)
        self.assertIn("Only the first ones are shown", text)

    def test_website_of_another_company(self):
        """ The people of a company see the websites of the others as any visitor. """
        website = self.env['website'].create({
            'name': "Other website", 'company_id': self.env['res.company'].create({'name': "Other company"}).id})
        self.cash.website_id = website
        self.draft.website_id = website
        groups = 'base.group_user,website.group_multi_website,website.group_website_restricted_editor'
        new_test_user(self.env, 'glossary_employee', groups=groups)
        new_test_user(self.env, 'glossary_designer', groups=f'{groups},website.group_website_designer')
        for login in ('glossary_employee', 'glossary_designer'):
            with self.subTest(login=login):
                self.authenticate(login, login)
                self._get(self.vat.website_url)
                self._get(f'/website/force/{website.id}?path=/glossary')
                self.assertEqual(self._get_entries(self._get('/glossary')), ["Cash flow", "Tax base", "Value added tax"])
                self._get(self.cash.website_url)
                self._get(self.draft.website_url, 403)

    def test_one_letter_at_a_time(self):
        """ A glossary with many terms does not send all of them in one page. """
        self.patch(self.env.registry['website'], '_get_myndaris_glossary', lambda website: [
            {**self.vat._get_entry(), 'name': f"{letter} {number}", 'letter': letter}
            for letter in 'AB' for number in range(250)])
        page = self._get('/glossary')
        self.assertEqual(len(self._get_entries(page)), 250)
        self.assertEqual([link.get('href') for link in self._find(page, 'o_myndaris_glossary_letters')[0].xpath('a')],
                         ['/glossary?letter=A', '/glossary?letter=B'])
        self.assertEqual(self._get_entries(self._get('/glossary?letter=B'))[0], "B 0")

    def test_term(self):
        self.vat.description = "<p>It is calculated on the tax base.</p>"
        page = self._get(self.vat.website_url)
        self.assertEqual(page.xpath('//h1')[0].text_content(), "Value added tax")
        self.assertIn("Value added tax: Meaning and Definition", page.xpath('//title')[0].text)
        self.assertEqual(page.xpath('//meta[@name="description"]/@content'), ["Tax that is added to the price."])
        self.assertIn("VAT, sales tax", self._find(page, 'o_myndaris_glossary_synonyms')[0].text_content())
        self.assertIn("Tax base", self._find(page, 'o_myndaris_glossary_related')[0].text_content())
        self.assertEqual(self._find(page, 'o_myndaris_glossary_previous')[0].xpath('span')[1].text, "Tax base")
        self.assertFalse(self._find(page, 'o_myndaris_glossary_next'))
        self.assertEqual([link.text for link in self._find(page, 'o_myndaris_glossary_link')], ["tax base"])
        data = self._get_data(page)
        self.assertEqual(data['DefinedTerm']['alternateName'], ["VAT", "sales tax"])
        self.assertTrue(data['DefinedTerm']['inDefinedTermSet']['url'].endswith('/glossary'))
        self.assertTrue(data['DefinedTerm']['url'].startswith('http'))
        self.assertEqual([item['name'] for item in data['BreadcrumbList']['itemListElement']],
                         ["Glossary", "Taxes", "Value added tax"])

    def test_hidden_terms(self):
        self._get(self.draft.website_url, 404)
        self.cash.website_id = self.env['website'].create({'name': "Second website"})
        self._get(self.cash.website_url, 404)
        self.assertNotIn("Secret ratio", self._get_entries(self._get('/glossary')))

    def test_empty_glossary(self):
        self.env['myndaris.glossary.term'].search([]).unlink()
        self.assertTrue(self._find(self._get('/glossary'), 'o_myndaris_glossary_empty'))

    def test_automatic_links(self):
        for _attempt in range(2):  # The second time, the page can come from the cache of Odoo.
            page = self._get('/glossary-test-prices')
            links = self._find(page, 'o_myndaris_glossary_link')
            self.assertEqual([link.text for link in links], ["VAT", "Cash flow"])
            self.assertEqual(links[0].get('title'), "Tax that is added to the price.")
            self.assertEqual(links[0].get('href'), self.vat.website_url)
        self.assertEqual(self.page.arch, self.arch, "The content does not change")
        self.cash.auto_link = False
        self.assertEqual(self._get_links('/glossary-test-prices'), ["VAT"])
        self.draft.action_publish()
        self.assertEqual(self._get_links('/glossary-test-prices'), ["VAT", "secret ratio"])

    def test_links_can_be_switched_off(self):
        self.assertEqual(len(self._get_links('/glossary-test-prices')), 2)
        self.websites.myndaris_glossary_max_links = 1
        self.assertEqual(self._get_links('/glossary-test-prices'), ["VAT"])
        self.websites.myndaris_glossary_tooltip = False
        link = self._find(self._get('/glossary-test-prices'), 'o_myndaris_glossary_link')[0]
        self.assertIsNone(link.get('title'))
        self.websites.myndaris_glossary_excluded_page_ids = self.page
        self.assertEqual(self._get_links('/glossary-test-prices'), [])
        self.websites.myndaris_glossary_excluded_page_ids = False
        self.websites.myndaris_glossary_link_pages = False
        self.assertEqual(self._get_links('/glossary-test-prices'), [])
        self.vat.description = "<p>It is calculated on the tax base.</p>"
        self.websites.myndaris_glossary_link_terms = False
        self.assertEqual(self._get_links(self.vat.website_url), [])

    def test_editors_do_not_receive_the_links(self):
        """ The website editor saves what it finds in the page. """
        new_test_user(self.env, 'glossary_designer', groups='base.group_user,website.group_website_designer')
        self.authenticate('glossary_designer', 'glossary_designer')
        self.assertEqual(self._get_links('/glossary-test-prices'), [])
        self.assertIn("Secret ratio", self._get_entries(self._get('/glossary')))
        self.assertTrue(self._find(self._get(self.draft.website_url), 'o_myndaris_glossary_note'))
        new_test_user(self.env, 'glossary_portal', groups='base.group_portal')
        self.authenticate('glossary_portal', 'glossary_portal')
        self.assertEqual(len(self._get_links('/glossary-test-prices')), 2)

    def test_sitemap(self):
        sitemap = self.url_open('/sitemap.xml', timeout=60).text
        for url in ('/glossary<', self.vat.website_url, f"/glossary/category/{self.env['ir.http']._slug(self.taxes)}"):
            self.assertIn(url, sitemap)
        self.assertNotIn(self.draft.website_url, sitemap)

    def test_credit(self):
        for url in ('/glossary', self.vat.website_url):
            self.assertNotIn(b'yndaris.com', self.url_open(url, timeout=60).content)
        self.websites.myndaris_glossary_credit = True
        for url in ('/glossary', self.vat.website_url):
            links = self._get(url).xpath('//a[@href="https://myndaris.com/"]')
            self.assertEqual([link.text for link in links], ["Powered by Myndaris"])
            self.assertEqual(links[0].get('rel'), "nofollow noopener")
