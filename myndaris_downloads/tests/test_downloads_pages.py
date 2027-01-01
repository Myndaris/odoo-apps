import json
from datetime import timedelta

from odoo import fields
from odoo.tests import HttpCase, tagged

from .common import DownloadsMixin


@tagged('post_install', '-at_install')
class TestDownloadsPages(DownloadsMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env['website'].search([], limit=1)
        cls.env['myndaris.download'].search([]).unlink()
        cls.env['myndaris.download.category'].search([]).unlink()
        cls.manuals, cls.prices, cls.empty = cls.env['myndaris.download.category'].create([
            {'name': "Manuals", 'sequence': 1, 'description': "How to use everything."},
            {'name': "Price Lists", 'sequence': 2},
            {'name': "Nothing Yet", 'sequence': 3},
        ])
        cls.english = cls.env.ref('base.lang_en')
        cls.french = cls.env.ref('base.lang_fr')
        cls.manual = cls._create_document(
            "Pump Manual", category_id=cls.manuals.id, summary="Installation and care.", keywords="HX-200",
            language_ids=[(6, 0, cls.english.ids)])
        cls.guide = cls._create_document(
            "Guide </script><script>alert(1)</script>", category_id=cls.manuals.id, summary="<b>Short</b>",
            language_ids=[(6, 0, cls.french.ids)], file=cls._create_file(filename='guide.docx'))
        cls.price_list = cls._create_document(
            "Prices 2027", category_id=cls.prices.id, file=cls._create_file(filename='prices.xlsx'))
        cls.loose = cls._create_document("Any Form")
        cls.draft = cls._create_document("Draft", category_id=cls.empty.id, is_published=False)

    def _get_sitemap(self):
        self.env['ir.attachment'].sudo().search([('url', '=like', '/sitemap%')]).unlink()
        return self.url_open('/sitemap.xml', timeout=60).text

    def test_first_page(self):
        page = self._get('/downloads')
        self.assertEqual(self._get_names(page), [self.guide.name, "Pump Manual", "Prices 2027", "Any Form"])
        self.assertEqual([title.text_content() for title in page.xpath('//h2[a or text()="Other documents"]')],
                         ["Manuals", "Price Lists", "Other documents"])
        categories = self._find(page, 'o_myndaris_downloads_categories')[0].xpath('./a')
        self.assertEqual([' '.join(link.text_content().split()) for link in categories],
                         ["All 4", "Manuals 2", "Price Lists 1"])
        self.assertEqual(page.xpath('//select[@name="kind"]/option/@value'), ['', 'pdf', 'document', 'spreadsheet'])
        self.assertEqual(page.xpath('//select[@name="language"]/option/text()')[1:], ["English (US)", "Français"])

    def test_filters(self):
        guide, manual = self.guide.name, self.manual.name
        category_url = self.manuals._get_public_path(self.website)
        for url, names in {
            '/downloads?search=hx-200': [manual],
            '/downloads?search=MANUAL+pump': [manual],
            '/downloads?search=manual+prices': [],
            '/downloads?search=prices.xlsx': ["Prices 2027"],
            '/downloads?search=100%25': [],
            '/downloads?kind=document': [guide],
            f'/downloads?language={self.english.id}': [manual],
            f'/downloads?language={self.french.id}&kind=pdf': [],
            category_url: [guide, manual],
            f'{category_url}?search=pump': [manual],
            # Anything that is not one of the options is ignored.
            f'{category_url}?kind=x&language=abc&page=7': [guide, manual],
        }.items():
            with self.subTest(url=url):
                self.assertEqual(self._get_names(self._get(url)), names)
        self.assertIn("No document matches your search", self._get('/downloads?search=zzz').text_content())
        self._get(self.empty._get_public_path(self.website), status=404)

    def test_category_page(self):
        page = self._get(f'/downloads/category/old-name-{self.manuals.id}')
        self.assertEqual(page.findtext('.//h1'), "Manuals")
        self.assertTrue(page.xpath('//link[@rel="canonical"]/@href')[0].endswith(
            self.manuals._get_public_path(self.website)))
        self.assertEqual(page.xpath('//meta[@name="description"]/@content'), ["How to use everything."])

    def test_categories_that_are_not_shown(self):
        """ The documents of a category of another website, or an archived one, are with the ones without category. """
        other_website = self.env['website'].create({'name': "Other Website"})
        path = self.prices._get_public_path(self.website)
        self.assertIn(path, self._get_sitemap())
        for values in ({'website_id': other_website.id}, {'website_id': False, 'active': False}):
            self.prices.write(values)
            with self.subTest(values=values):
                page = self._get('/downloads')
                self.assertEqual(self._get_names(page), [self.guide.name, "Pump Manual", "Any Form", "Prices 2027"])
                for text in (page.text_content(), self._get(self.price_list.website_url).text_content()):
                    self.assertNotIn("Price Lists", text)
                self._get(path, status=404)
                self.assertNotIn(path, self._get_sitemap())

    def test_more_pages(self):
        for number in range(25):
            self._create_document(f"Sheet {number:02}", category_id=self.prices.id)
        page = self._get('/downloads')
        self.assertEqual(sum(name.startswith("Sheet") for name in self._get_names(page)), 5)
        self.assertIn("See all (26)", ' '.join(page.text_content().split()))
        url = self.prices._get_public_path(self.website)
        page = self._get(f'{url}?search=sheet')
        self.assertEqual(len(self._get_names(page)), 24)
        self.assertTrue(any(f'{url}/page/2?search=sheet' in link for link in page.xpath('//a/@href')))
        self.assertEqual(self._get_names(self._get(f'{url}/page/2?search=sheet')), ["Sheet 24"])

    def test_document_page(self):
        self.manual.version_ids = [(0, 0, self._create_file(name='2.0', date='2027-03-01', notes="New chapter"))]
        page = self._get(f'/downloads/old-title-{self.manual.id}')
        self.assertEqual(page.findtext('.//h1').strip(), "Pump Manual")
        self.assertIn("Pump Manual", page.findtext('.//title'))
        self.assertEqual(page.xpath('//meta[@name="description"]/@content'), ["Installation and care."])
        self.assertTrue(page.xpath('//link[@rel="canonical"]/@href')[0].endswith(self.manual.website_url))
        self.assertEqual([item.text_content() for item in page.xpath("//dl[contains(@class, 'o_myndaris_download_data')]//dd")],
                         ['2.0', '03/01/2027', "PDF", "1 KB", "English (US)"])
        self.assertIn("New chapter", page.text_content())
        self.assertEqual(len(page.xpath(f'//a[contains(@href, "{self.manual.website_url}/file/")]')), 1, "The older one")
        self.assertEqual(self._get_names(page), [self.guide.name], "Another one of the category")
        data = next(json.loads(script.text) for script in page.xpath('//script[@type="application/ld+json"]')
                    if 'BreadcrumbList' in script.text)
        self.assertEqual([item['name'] for item in data['itemListElement']], ["Downloads", "Manuals", "Pump Manual"])
        self.manual.related_ids = self.price_list | self.draft
        self.assertEqual(self._get_names(self._get(self.manual.website_url)), ["Prices 2027"])

    def test_texts_are_escaped(self):
        for url in ('/downloads', self.guide.website_url, '/downloads/block', '/downloads?search=<b>Short</b>'):
            text = self.url_open(url, timeout=60).text
            self.assertNotIn("<script>alert(1)", text)
            self.assertNotIn("<b>Short</b>", text)

    def test_description_for_search_engines(self):
        description = '//meta[@name="description"]/@content'
        self.assertEqual(self._get('/downloads').xpath(description),
                         ["Manuals, catalogs and all the documents that you need."])
        self.env.ref('myndaris_downloads.downloads').website_meta_description = "All our manuals."
        self.assertEqual(self._get('/downloads').xpath(description), ["All our manuals."])

    def test_managers_know_what_the_visitors_see(self):
        tag = self.env['res.partner.category'].create({'name': "Dealers"})
        notice = "You see the button because you manage the downloads."
        for access, text in (('form', "Visitors have to fill in a short form first."),
                             ('user', "Visitors have to sign in first."),
                             ('tag', "Only the customers with one of its tags can download it.")):
            self.manual.write({'access': access, 'access_tag_ids': [(6, 0, tag.ids)]})
            with self.subTest(access=access):
                self.authenticate(None, None)
                self.assertNotIn(notice, self._get(self.manual.website_url).text_content())
                self.authenticate('admin', 'admin')
                page = ' '.join(self._get(self.manual.website_url).text_content().split())
                self.assertIn(f'{text} {notice}', page)
        self.manual.access = 'public'
        self.assertNotIn(notice, self._get(self.manual.website_url).text_content())

    def test_managers_see_the_drafts(self):
        self.draft.version_ids.unlink()
        self.authenticate('admin', 'admin')
        page = self._get(self.draft.website_url)
        self.assertIn("Visitors cannot see this page now", page.text_content())
        self.assertIn("This document has no file yet", page.text_content())
        self.assertIn("Draft", self._get_names(self._get('/downloads')))

    def test_empty_page(self):
        self.env['myndaris.download'].search([]).unlink()
        page = self._get('/downloads')
        self.assertIn("There are no documents yet", page.text_content())
        self.assertFalse(self._find(page, 'o_myndaris_downloads_filters'))
        self.authenticate('admin', 'admin')
        self.assertIn("Add your first document", self._get('/downloads').text_content())

    def test_block(self):
        ids = f'{self.loose.id},{self.draft.id},{self.manual.id}'
        for url, names in {
            f'/downloads/block?documents={ids}&design=table': ["Any Form", "Pump Manual"],
            f'/downloads/block?categories={self.prices.id}': ["Prices 2027"],
            '/downloads/block?limit=3': ["Any Form", self.guide.name, "Prices 2027"],
            '/downloads/block?categories=x,-1,99999999999999999999&limit=1000000': [
                "Any Form", self.guide.name, "Prices 2027", "Pump Manual"],
        }.items():
            with self.subTest(url=url):
                page = self._get(url)
                self.assertEqual(self._get_names(page), names)
                self.assertEqual(bool(page.xpath('//table')), 'table' in url)
        url = f'/downloads/block?documents={self.draft.id}'
        self.assertFalse(self.url_open(url, timeout=60).text.strip())

    def test_credit(self):
        link = '//a[@href="https://myndaris.com/"]'
        for url in ('/downloads', self.manual.website_url):
            self.assertNotIn("Powered by Myndaris", self.url_open(url, timeout=60).text)
        self.website.myndaris_downloads_credit = True
        credit = self._get('/downloads').xpath(link)
        self.assertEqual([(item.text, item.get('rel'), item.get('target')) for item in credit],
                         [("Powered by Myndaris", 'nofollow noopener', '_blank')])

    def test_search_engines(self):
        """ The sitemap and the search of the website only have what everybody can see. """
        text = self._get_sitemap()
        for path in ('/downloads', self.manuals._get_public_path(self.website), self.manual.website_url):
            self.assertIn(f'{path}</loc>', text)
        self.assertNotIn(self.draft.website_url, text)
        self.price_list.write({'name': "Prices of Pumps", 'date_to': fields.Datetime.now() - timedelta(hours=1)})
        self.assertIn(self.manual.website_url, self.url_open('/website/search?search=pump', timeout=60).text)
        self.assertNotIn("Prices of Pumps", self.url_open('/website/search?search=pumps', timeout=60).text)
