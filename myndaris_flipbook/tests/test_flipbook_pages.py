import io
import json
import re

from PIL import Image

from odoo.tests import HttpCase, new_test_user, tagged

from .common import FlipbookMixin


@tagged('post_install', '-at_install')
class TestFlipbookPages(FlipbookMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env['website'].search([], limit=1)
        cls.env['myndaris.flipbook'].search([]).is_published = False
        cls.data = cls._make_pdf(4)
        cls.flipbook = cls._create_flipbook(
            data=cls.data, first_page=cls._to_field(cls._make_image()), summary="Twelve new plants")
        cls.path = f'/flipbook/{cls.flipbook.id}'

    def _get_options(self, page):
        return json.loads(self._find(page, 'o_myndaris_flipbook')[0].get('data-options'))

    def _count_visit(self, url=None):
        """ Do the same as the viewer when it shows the first pages. """
        token = re.search(r'csrf_token: "([^"]+)"', self._get('/flipbook').text)[1]
        return self.url_open(url or f'{self.path}/visit', data={'csrf_token': token}, timeout=60)

    def test_page(self):
        page = self._get_page(self.flipbook.website_url)
        self.assertEqual(page.xpath('//h1')[0].text_content().strip(), "Spring Catalog")
        options = self._get_options(page)
        self.assertEqual(options['layout'], 'auto')
        self.assertFalse(options['rtl'])
        self.assertEqual(self._get(options['pdf']).content, self.data)
        foot = self._find(page, 'o_myndaris_flipbook_foot')[0]
        self.assertEqual(foot.xpath('./a[1]/@href'), [options['pdf']], "A normal link, without the viewer")
        buttons = self._find(page, 'o_myndaris_flipbook')[0].xpath('.//button')
        self.assertTrue(buttons)
        self.assertTrue(all(button.get('disabled') for button in buttons), "They do nothing without the script")
        self.assertTrue(page.xpath('//meta[@property="og:image"][contains(@content, "/cover")]'))

    def test_address_of_the_page(self):
        response = self.url_open(f'/flipbook/old-name-{self.flipbook.id}', timeout=60, allow_redirects=False)
        self.assertEqual(response.status_code, 301)
        self.assertTrue(response.headers['Location'].endswith(self.flipbook.website_url))
        for path in ('/flipbook/nothing', '/flipbook/0', '/flipbook/99999999999999999999', '/flipbook/x-987654321'):
            self._get(path, status=404)

    def test_parts_of_the_file(self):
        """ The viewer only asks for the parts that it needs, so that big files open fast. """
        response = self._get(f'{self.path}/pdf')
        self.assertEqual(response.headers['Accept-Ranges'], 'bytes')
        self.assertEqual(int(response.headers['Content-Length']), len(self.data))
        self.assertEqual(response.headers['Content-Type'], 'application/pdf')
        response = self._get(f'{self.path}/pdf', status=206, headers={'Range': 'bytes=10-29'})
        self.assertEqual(response.content, self.data[10:30])
        self.assertEqual(response.headers['Content-Range'], f'bytes 10-29/{len(self.data)}')

    def test_download(self):
        page = self._get_page(self.flipbook.website_url)
        url = self._find(page, 'o_myndaris_flipbook_tools_end')[0].xpath('./a/@href')[0]
        disposition = self._get(url).headers['Content-Disposition']
        self.assertTrue(disposition.startswith('attachment'))
        self.assertIn('catalog.pdf', disposition)
        self.flipbook.write({'show_download': False, 'pdf_name': False})
        page = self._get_page(self.flipbook.website_url)
        self.assertFalse(self._find(page, 'o_myndaris_flipbook_tools_end')[0].xpath('./a'))
        disposition = self._get(f'{self.path}/pdf?download=1').headers.get('Content-Disposition', '')
        self.assertFalse(disposition.startswith('attachment'))

    def test_cover(self):
        self.assertEqual(Image.open(io.BytesIO(self._get(f'{self.path}/cover').content)).size, (600, 900))
        self.flipbook.cover = self._to_field(self._make_image(300, 300))
        self.assertEqual(Image.open(io.BytesIO(self._get(f'{self.path}/cover').content)).size, (300, 300))
        self.flipbook.write({'cover': False, 'first_page': False})
        self._get(f'{self.path}/cover', status=404)
        self._get(self.flipbook.website_url)
        self._get('/flipbook')

    def test_hidden_flipbooks(self):
        """ With a guessed number, nobody gets a flipbook that is not published on this website. """
        other_website = self.env['website'].create({'name': "Other Website"})
        portal = new_test_user(self.env, 'flipbook_portal', 'base.group_portal')
        paths = [self.path, self.flipbook.website_url, f'{self.path}/pdf', f'{self.path}/cover']
        for values in ({'is_published': False}, {'is_published': True, 'website_id': other_website.id},
                       {'website_id': False, 'active': False}):
            self.flipbook.write(values)
            for login in (None, portal.login):
                self.authenticate(login, login)
                for path in paths:
                    with self.subTest(values=values, login=login, path=path):
                        self.assertNotIn("Spring Catalog", self._get(path, status=404).text)
                self.assertNotIn("Spring Catalog", self._get('/flipbook').text)
                self.assertNotIn("Spring Catalog", self._get(f'/flipbook/block?flipbook={self.flipbook.id}').text)
        self._count_visit()
        self.assertFalse(self.flipbook.visit_count)

    def test_the_files_are_only_given_by_these_pages(self):
        """ The general addresses of Odoo do not give the files of the flipbooks. """
        for field in ('pdf', 'first_page'):
            response = self.url_open(f'/web/content/myndaris.flipbook/{self.flipbook.id}/{field}', timeout=60)
            self.assertNotEqual(response.status_code, 200, field)

    def test_manager_sees_it_before_publishing(self):
        self.flipbook.is_published = False
        self.authenticate('admin', 'admin')
        page = self._get_page(self.flipbook.website_url)
        self.assertIn("not published", self._find(page, 'o_myndaris_flipbook_page')[0].text_content())
        self._get(f'{self.path}/pdf')

    def test_visits(self):
        """ One visit per visitor and day, and never the ones of those who manage the website. """
        self._get(self.flipbook.website_url)
        self.assertEqual(self.flipbook.visit_count, 0, "Only the viewer counts it")
        self.authenticate(None, None)
        for _time in range(3):
            self.assertEqual(self._count_visit().status_code, 204)
        self.env.invalidate_all()
        self.assertEqual(self.flipbook.visit_count, 1)
        self.authenticate(None, None)
        self._count_visit()
        self.env.invalidate_all()
        self.assertEqual(self.flipbook.visit_count, 2)
        self.authenticate('admin', 'admin')
        self._count_visit()
        self.env.invalidate_all()
        self.assertEqual(self.flipbook.visit_count, 2)
        self.assertEqual(self.url_open(f'{self.path}/visit', timeout=60).status_code, 405, "It needs a form")

    def test_list(self):
        page = self._get_page('/flipbook')
        titles = [link.text_content() for link in self._find(page, 'o_myndaris_flipbook_title')]
        self.assertEqual(titles, ["Spring Catalog"])
        self.flipbook.is_published = False
        page = self._get_page('/flipbook')
        self.assertFalse(self._find(page, 'o_myndaris_flipbook_title'))
        self.assertNotIn("Create your first", self._find(page, 'o_myndaris_flipbooks_page')[0].text_content())

    def test_block(self):
        url = f'/flipbook/block?flipbook={self.flipbook.id}'
        self.assertTrue(self._find(self._get_page(url), 'o_myndaris_flipbook'))
        page = self._get_page(f'{url}&design=cover')
        self.assertFalse(self._find(page, 'o_myndaris_flipbook'))
        self.assertTrue(self._find(page, 'o_myndaris_flipbook_teaser'))
        self.assertFalse(self._find(page, 'alert'))
        for value in ('', 'x', '-1', '999999999999', '²'):
            with self.subTest(value=value):
                self.assertFalse(self._get(f'/flipbook/block?flipbook={value}').text.strip())
        self.authenticate('admin', 'admin')
        self.assertIn("There is no flipbook", self._get('/flipbook/block').text)
        self.assertNotIn("not published", self._get(url).text)
        self.flipbook.is_published = False
        for design in ('book', 'cover'):
            self.assertIn("not published", self._get(f'{url}&design={design}').text, "Only the managers see this block")

    def test_credit(self):
        urls = ['/flipbook', self.flipbook.website_url]
        for url in urls:
            self.assertFalse(self._get_page(url).xpath('//a[contains(@href, "myndaris.com")]'), url)
        self.website.myndaris_flipbook_credit = True
        for url in urls:
            self.assertEqual(
                [link.text for link in self._get_page(url).xpath('//a[@href="https://myndaris.com/"]')],
                ["Powered by Myndaris"], url)

    def test_search_and_sitemap(self):
        link = f'//div[@id="wrap"]//a[contains(@href, "{self.flipbook.website_url}")]'
        search = '/website/search?search=Spring%20Catalog'
        self.assertTrue(self._get_page(search).xpath(link))
        website = self.website.with_user(self.website.user_id)
        locations = [page['loc'] for page in website._enumerate_pages(query_string='/flipbook')]
        self.assertIn(self.flipbook.website_url, locations)
        self.assertIn('/flipbook', locations)
        self.flipbook.is_published = False
        self.assertFalse(self._get_page(search).xpath(link))
