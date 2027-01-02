from datetime import date

from lxml import etree

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged

from .common import FlipbookMixin


@tagged('post_install', '-at_install')
class TestFlipbook(FlipbookMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env['website'].search([], limit=1)
        cls.flipbook = cls._create_flipbook()

    def _set_limit(self, size):
        self.env['ir.config_parameter'].set_str('myndaris_flipbook.max_file_size', str(size))

    def test_pages_and_size(self):
        self.assertEqual(self.flipbook.page_count, 3)
        self.assertEqual(self.flipbook.pdf_size, len(self._make_pdf()))
        self.flipbook.pdf = self._to_field(self._make_pdf(5))
        self.assertEqual(self.flipbook.page_count, 5)

    def test_only_pdf_files(self):
        for data in (b'<html><script>alert(1)</script></html>', self._make_image(), b'x' * 1024 + b'%PDF-1.4'):
            with self.subTest(data=data[:10]):
                with self.assertRaisesRegex(ValidationError, "not a PDF"):
                    self._create_flipbook(data=data)
                with self.assertRaisesRegex(ValidationError, "not a PDF"):
                    self.flipbook.pdf = self._to_field(data)
        # Some programs write a few characters before the mark.
        self.assertEqual(self._create_flipbook(data=b'\r\n' + self._make_pdf()).pdf_name, 'catalog.pdf')

    def test_damaged_file(self):
        """ The library of the server does not understand it, but the browser may open it. """
        with self.assertLogs('odoo.addons.myndaris_flipbook.models.flipbook', 'WARNING'):
            flipbook = self._create_flipbook(data=b'%PDF-1.7\nnothing that can be read')
        self.assertEqual(flipbook.page_count, 0)

    def test_password(self):
        with self.assertRaisesRegex(ValidationError, "password"):
            self._create_flipbook(data=self._make_pdf(password='secret'))

    def test_biggest_file(self):
        self._set_limit(1)
        big = self._make_pdf() + b' ' * 1024 ** 2
        with self.assertRaisesRegex(ValidationError, "too big"):
            self._create_flipbook(data=big)
        self._set_limit(2)
        self._create_flipbook(data=big)
        for value in (0, 'x', -3):
            self._set_limit(value)
            self.assertEqual(self.env['myndaris.flipbook']._get_max_size(), 90, value)

    def test_form_knows_the_limit(self):
        self._set_limit(7)
        self.env.invalidate_all()
        self.assertEqual(self.flipbook.max_size, 7)
        new = self.env['myndaris.flipbook'].onchange({}, [], {'max_size': {}})
        self.assertEqual(new['value']['max_size'], 7, "Also before the flipbook is saved")

    def test_settings(self):
        settings = self.env['res.config.settings'].create({'myndaris_flipbook_max_file_size': 20})
        settings.execute()
        self.assertEqual(self.env['myndaris.flipbook']._get_max_size(), 20)
        with self.assertRaises(ValidationError):
            settings.myndaris_flipbook_max_file_size = 0

    def test_cover(self):
        """ The first page is the cover until somebody adds another one, and a new file makes it old. """
        self.assertIsNone(self.flipbook._get_cover_field())
        image = self._to_field(self._make_image())
        self.flipbook.first_page = image
        self.assertEqual(self.flipbook._get_cover_field(), 'first_page')
        self.flipbook.cover = image
        self.assertEqual(self.flipbook._get_cover_field(), 'cover')
        self.flipbook.pdf = self._to_field(self._make_pdf(4))
        self.assertFalse(self.flipbook.first_page)
        self.assertTrue(self.flipbook.cover)
        self.flipbook.write({'pdf': self._to_field(self._make_pdf(2)), 'first_page': image})
        self.assertTrue(self.flipbook.first_page)

    def test_copy(self):
        self.flipbook.first_page = self._to_field(self._make_image())
        copy = self.flipbook.copy()
        self.assertEqual(copy.name, "Spring Catalog (copy)")
        self.assertEqual(copy.page_count, 3)
        self.assertTrue(copy.first_page)
        self.assertFalse(copy.is_published)

    def test_archive(self):
        self.flipbook.active = False
        self.assertFalse(self.flipbook.is_published)

    def test_address(self):
        """ The address has the title in the main language of the website, and it is complete in the link. """
        self.assertEqual(self.flipbook.website_url, f'/flipbook/spring-catalog-{self.flipbook.id}')
        self.assertTrue(self.flipbook.page_link.startswith('http'))
        self.assertTrue(self.flipbook.page_link.endswith(self.flipbook.website_url))

    def test_address_while_editing(self):
        """ The link does not change until the new title is saved. """
        values = self.flipbook.onchange({'name': "Summer Catalog"}, ['name'], {'name': {}, 'page_link': {}})['value']
        self.assertEqual(values.get('page_link', self.flipbook.page_link), self.flipbook.page_link)
        self.assertFalse(self.env['myndaris.flipbook'].new({'name': "New"}).page_link)

    def test_form_sends_the_file_once(self):
        """ Each onchange sends everything that is not saved yet, with the whole PDF. """
        self.env.user.group_ids += self.env.ref('website.group_multi_website')
        view = self.env.ref('myndaris_flipbook.flipbook_view_form')
        form = etree.fromstring(self.env['myndaris.flipbook'].get_view(view.id, 'form')['arch'])
        self.assertTrue(form.xpath('//field[@name="website_id"]'))
        self.assertFalse(form.xpath('//field[@on_change="1"]/@name'))

    def test_visits(self):
        Visit = self.env['myndaris.flipbook.visit']
        other = self._create_flipbook("Menu")
        for flipbook, day, times in ((self.flipbook, 1, 3), (self.flipbook, 2, 1), (other, 1, 2)):
            for _time in range(times):
                Visit._add_one(flipbook, date(2026, 5, day))
        self.assertEqual(self.flipbook.visit_count, 4)
        Visit._gc_join_totals()
        rows = Visit.search([('flipbook_id', 'in', (self.flipbook | other).ids)])
        self.assertCountEqual(
            [(row.flipbook_id, row.date.day, row.count) for row in rows],
            [(self.flipbook, 1, 3), (self.flipbook, 2, 1), (other, 1, 2)])

    def test_rights(self):
        designer = new_test_user(
            self.env, 'flipbook_designer', 'base.group_user,website.group_website_designer')
        editor = new_test_user(
            self.env, 'flipbook_editor', 'base.group_user,website.group_website_restricted_editor')
        employee = new_test_user(self.env, 'flipbook_employee', 'base.group_user')
        Flipbook = self.env['myndaris.flipbook']
        created = Flipbook.with_user(designer).create({
            'name': "Mine", 'pdf': self._to_field(self._make_pdf()), 'pdf_name': 'mine.pdf'})
        self.assertEqual(created.page_count, 3)
        self.assertEqual(self.flipbook.with_user(editor).name, "Spring Catalog")
        with self.assertRaises(AccessError):
            self.flipbook.with_user(editor).write({'name': "Changed"})
        with self.assertRaises(AccessError):
            self.flipbook.with_user(editor).read(['pdf'])
        for user in (employee, self.env.ref('base.public_user')):
            with self.subTest(user=user.login), self.assertRaises(AccessError):
                self.flipbook.with_user(user).check_access('read')
        with self.assertRaises(AccessError):
            self.env['myndaris.flipbook.visit'].with_user(designer).create({
                'flipbook_id': self.flipbook.id, 'date': '2026-05-01', 'count': 1000})

    def test_companies(self):
        """ Nobody sees the flipbooks of the websites of other companies. """
        company = self.env['res.company'].create({'name': "Other Company"})
        website = self.env['website'].create({'name': "Other Website", 'company_id': company.id})
        other = self._create_flipbook("Private", website_id=website.id)
        designer = new_test_user(
            self.env, 'flipbook_designer', 'base.group_user,website.group_website_designer')
        found = self.env['myndaris.flipbook'].with_user(designer).search([('id', 'in', (other | self.flipbook).ids)])
        self.assertEqual(found, self.flipbook)
