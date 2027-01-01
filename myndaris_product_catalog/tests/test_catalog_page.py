from freezegun import freeze_time

from odoo.tests import HttpCase, tagged

from .common import CatalogCommon


@tagged('-at_install', 'post_install')
class TestCatalogPage(CatalogCommon, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.catalog = cls._create_catalog(cover_title="Spring Plants", cover_season="Season of roses", cover_image=cls._image(), valid_until='2027-06-30')
        cls.catalog._finish(b'%PDF-1.4 catalog')
        cls.catalog.write({'pdf_size': 1_200_000, 'page_count': 12})
        cls.catalog.action_create_link()
        cls.path = f'/product-catalog/{cls.catalog.public_token}'

    def test_page(self):
        response = self.url_open(self.path)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Spring Plants", response.text)
        self.assertIn("Green Corner", response.text)
        self.assertIn("PDF, 12 pages, 1.1 MB", response.text)
        self.assertIn(f'{self.path}/download', response.text)
        self.assertIn('noindex', response.headers['X-Robots-Tag'])
        self.assertNotIn("Powered by Myndaris", response.text)
        self.catalog.show_credit = True
        self.assertEqual(self.url_open(self.path).text.count("Powered by Myndaris"), 1)
        cover = self.url_open(f'{self.path}/cover')
        self.assertEqual(cover.status_code, 200)
        self.assertTrue(cover.headers['Content-Type'].startswith('image/'))

    def test_page_says_the_same_as_the_pdf(self):
        """The changes of the settings wait for the next PDF, also on the page."""
        self.catalog.write({'cover_title': "Autumn Plants", 'cover_season': "Season of leaves", 'cover_image': False, 'valid_until': '2027-09-30'})
        page = self.url_open(self.path).text
        for text in ("Spring Plants", "Season of roses", "06/30/2027", f'{self.path}/cover'):
            self.assertIn(text, page)
        self.assertNotIn("Autumn Plants", page)
        self.assertEqual(self.url_open(f'{self.path}/cover').status_code, 200)
        self.assertIn('Spring Plants.pdf', self.url_open(f'{self.path}/download').headers['Content-Disposition'])
        # Without cover or prices, the PDF has no photo, season or date
        self.catalog.write({'cover_image': self._image(), 'has_cover': False, 'price_mode': 'none'})
        self.catalog._finish(b'%PDF-1.4 catalog')
        page = self.url_open(self.path).text
        self.assertIn("Autumn Plants", page)
        for text in ("Season of leaves", "09/30/2027", f'{self.path}/cover'):
            self.assertNotIn(text, page)
        self.assertEqual(self.url_open(f'{self.path}/cover').status_code, 404)

    def test_download(self):
        response = self.url_open(f'{self.path}/download')
        self.assertEqual(response.content, b'%PDF-1.4 catalog')
        self.assertIn('attachment', response.headers['Content-Disposition'])
        self.assertIn('Spring Plants.pdf', response.headers['Content-Disposition'])
        self.assertEqual(self.catalog.download_count, 1)
        # The programs that only check the link are not counted
        self.opener.head(f'{self.base_url()}{self.path}/download')
        self.assertEqual(self.catalog.download_count, 1)

    def assertClosed(self, path):
        for address in (path, f'{path}/download', f'{path}/cover'):
            response = self.url_open(address)
            self.assertEqual(response.status_code, 404)
            self.assertNotIn("Spring Plants", response.text)

    def test_links_that_do_not_work(self):
        self.assertClosed('/product-catalog/' + 'a' * 43)
        self.assertClosed('/product-catalog/x%00y')
        self.catalog.public_until = '2027-01-31'
        with freeze_time('2027-02-02 12:00:00'):
            self.catalog.invalidate_recordset(['public_expired'])
            self.assertTrue(self.catalog.public_expired)
            self.assertClosed(self.path)
        self.catalog.invalidate_recordset(['public_expired'])
        self.catalog.active = False
        self.assertClosed(self.path)
        self.catalog.active = True
        self.catalog.action_withdraw_link()
        self.assertClosed(self.path)
        self.catalog.action_create_link()
        self.assertNotIn(self.path, self.catalog.public_url)
