from datetime import timedelta
from io import BytesIO

from PIL import Image

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged

from ..tools import clean_filename, format_size, split_filename
from .common import DownloadsMixin


@tagged('post_install', '-at_install')
class TestDownloads(DownloadsMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env['website'].search([], limit=1)

    def _create_answer(self, document, **values):
        return self.env['myndaris.download.answer'].create({
            'name': "Ana Example",
            'email': 'ana@example.com',
            'consent_text': "I agree.",
            'document_ids': [(4, document.id)],
            'website_id': self.website.id,
            'company_id': self.website.company_id.id,
            **values,
        })

    def test_file_names(self):
        for filename, expected in {
            'pump_manual_v2.1.pdf': ("Pump manual", '2.1'),
            'Price list 2027.xlsx': ("Price list 2027", ''),
            'certificate-iso-rev3.pdf': ("Certificate iso", '3'),
            'Two  spaces.and.dots.zip': ("Two spaces.and.dots", ''),
            'v2.pdf': ("V2", ''),
        }.items():
            with self.subTest(filename=filename):
                self.assertEqual(split_filename(filename), expected)
        self.assertEqual(clean_filename('C:\\docs\\Catálogo\x00\u202e.pdf'), "Catálogo.pdf")
        self.assertEqual(clean_filename('../../Cata\u0301logo.pdf'), "Catálogo.pdf")

    def test_sizes(self):
        for size, expected in {1: "1 KB", 870400: "850 KB", 2516582: "2.4 MB", 52428800: "50 MB", 1572864000: "1.5 GB"}.items():
            with self.subTest(size=size):
                self.assertEqual(format_size(self.env, size), expected)

    def test_new_version_keeps_the_link(self):
        document = self._create_document(file=self._create_file(filename='manual.pdf', name='1.0'))
        first, link = document.version_id, document.file_link
        self.assertTrue(link.endswith(f'/downloads/pump-manual-{document.id}/file'))
        second = self.env['myndaris.download.version'].with_context(document.action_new_version()['context']).create(
            self._create_file(b'Second edition!', 'manual.docx', name='2.0'))
        self.assertEqual(document.version_id, second)
        self.assertEqual((second.name, second.file_size, document.file_type), ('2.0', 15, 'document'))
        self.assertEqual(document.file_link, link)
        self.assertEqual(document.version_ids.filtered('is_current'), second)

        first.action_make_current()
        self.assertEqual((document.version_id, document.file_type, second.is_current), (first, 'pdf', False))
        first.unlink()
        self.assertEqual(document.version_id, second)
        second.unlink()
        self.assertEqual((document.state, document.file_type), ('no_file', False))

    def test_allowed_files(self):
        for content, filename in ((b'x', 'virus.exe'), (b'x', 'page.html'), (b'x', 'noextension'), (b'', 'empty.pdf')):
            with self.subTest(filename=filename), self.assertRaises(ValidationError):
                self._create_document(file=self._create_file(content, filename))
        settings = self.env['res.config.settings'].create({
            'myndaris_downloads_allowed_extensions': ".EXE; pdf,pdf", 'myndaris_downloads_max_file_size': 1})
        settings.execute()
        self.assertEqual(self.env['res.config.settings'].create({}).myndaris_downloads_allowed_extensions, "exe, pdf")
        self.assertEqual(self._create_document(file=self._create_file(b'x', 'tool.exe')).file_type, 'software')
        with self.assertRaises(ValidationError):
            self._create_document(file=self._create_file(b'x' * (1024 ** 2 + 1)))
        with self.assertRaises(ValidationError):
            self._create_document(file=self._create_file(b'x', 'list.docx'))

    def test_photos_are_not_changed(self):
        stream = BytesIO()
        Image.new('RGB', (2400, 1200), '#336699').save(stream, 'PNG')
        document = self._create_document(file=self._create_file(stream.getvalue(), 'photo.png'))
        self.assertEqual(document.version_id.file_size, len(stream.getvalue()))

    def test_state(self):
        now = fields.Datetime.now()
        hour = timedelta(hours=1)
        document = self._create_document()
        self.assertEqual(document.state, 'visible')
        document.date_from = now + hour
        self.assertEqual(document.state, 'scheduled')
        document.write({'date_from': now - 2 * hour, 'date_to': now - hour})
        self.assertEqual(document.state, 'expired')
        document.action_unpublish()
        self.assertEqual(document.state, 'hidden')
        document.action_publish()
        document.active = False
        self.assertFalse(document.is_published)

    def test_copy(self):
        document = self._create_document(date_from='2027-01-01 00:00:00')
        copy = document.copy()
        self.assertEqual(copy.name, "Pump Manual (copy)")
        self.assertFalse(copy.version_ids or copy.version_id or copy.is_published or copy.date_from)

    def test_access_rights(self):
        document = self._create_document()
        answer = self._create_answer(document)
        manager = new_test_user(self.env, 'downloads_manager', 'base.group_user,myndaris_downloads.group_downloads_manager')
        editor = new_test_user(self.env, 'downloads_editor', 'base.group_user,website.group_website_restricted_editor')
        self.assertEqual(document.with_user(manager).version_id.filename, 'manual.pdf')
        self.assertEqual(answer.with_user(manager).name, "Ana Example")
        with self.assertRaises(AccessError):
            answer.with_user(manager).write({'name': "Other"})
        self.assertEqual(document.with_user(editor).name, "Pump Manual")
        with self.assertRaises(AccessError):
            document.with_user(editor).read(['cover'])
        users = editor | new_test_user(self.env, 'downloads_portal', 'base.group_portal') | self.env.ref('base.public_user')
        for user in users:
            with self.subTest(user=user.login):
                for record in (document.version_id, answer):
                    with self.assertRaises(AccessError):
                        record.with_user(user).check_access('read')
                with self.assertRaises(AccessError):
                    document.with_user(user).write({'name': "Other"})

    def test_companies(self):
        company = self.env['res.company'].create({'name': "Other Company"})
        website = self.env['website'].create({'name': "Other Website", 'company_id': company.id})
        document = self._create_document(website_id=website.id)
        manager = new_test_user(self.env, 'downloads_manager', 'base.group_user,myndaris_downloads.group_downloads_manager')
        self.assertFalse(self.env['myndaris.download'].with_user(manager).search([('id', '=', document.id)]))
        self.assertFalse(self.env['myndaris.download.version'].with_user(manager).search([('document_id', '=', document.id)]))

    def test_counts(self):
        document, other = self._create_document(), self._create_document("Other")
        Count = self.env['myndaris.download.count']
        for date in ('2027-01-04', '2027-01-04', '2027-01-05'):
            Count._add_one(document, date)
        Count._add_one(other, '2027-01-04')
        counts = Count.search([('document_id', '=', document.id)])
        self.assertEqual(counts.mapped('count'), [1, 1, 1])
        self.assertEqual(document.download_count, 3)
        Count._gc_join_totals()
        self.assertEqual(counts.exists().mapped(lambda item: (str(item.date), item.count)),
                         [('2027-01-05', 1), ('2027-01-04', 2)])
        self.assertEqual((document.download_count, other.download_count), (3, 1))

    def test_retention(self):
        document = self._create_document()
        old, recent = self._create_answer(document), self._create_answer(document)
        old.flush_recordset()
        self.env.cr.execute("UPDATE myndaris_download_answer SET create_date = %s WHERE id = %s",
                            (fields.Datetime.now() - timedelta(days=100), old.id))
        old.invalidate_recordset()
        for months, expected in ((0, old | recent), (4, old | recent), (3, recent)):
            self.website.myndaris_downloads_retention_months = months
            self.env['website']._gc_myndaris_download_answers()
            self.assertEqual((old | recent).exists(), expected)
        self.assertEqual(document.answer_count, 1)

    def test_website_settings(self):
        for url in ('javascript:alert(1)', '//example.com', 'privacy'):
            with self.subTest(url=url), self.assertRaises(ValidationError):
                self.website.myndaris_downloads_privacy_url = url
        self.website.myndaris_downloads_privacy_url = '/privacy'
        with self.assertRaises(ValidationError):
            self.website.myndaris_downloads_retention_months = -1
        with self.assertRaises(UserError):
            self.env['res.config.settings'].create({'myndaris_downloads_max_file_size': 0})
        self.assertIn(self.website.company_id.name, self.website._get_myndaris_downloads_consent())

    def test_without_the_shop(self):
        """ The products are optional: without the shop, the document works and the field is empty. """
        if 'product.template' in self.env:
            self.skipTest("The products are installed")
        document = self._create_document()
        self.assertFalse(document.has_shop)
        self.assertEqual(self.env['myndaris.download.product']._selection_product_ref(), [])
        self.assertEqual(document._get_shop_products(self.website), [])
