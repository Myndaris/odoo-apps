import json
from datetime import timedelta
from io import BytesIO
from unittest.mock import patch

from PIL import Image

from odoo import fields
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tools import BinaryBytes

from ..controllers import limits
from .common import DownloadsMixin


@tagged('post_install', '-at_install')
class TestDownloadsFiles(DownloadsMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env['website'].search([], limit=1)
        cls.env['myndaris.download'].search([]).unlink()
        cls.document = cls._create_document()
        cls.path = cls.document._get_file_path()

    def _download(self, path=None, status=200, **kwargs):
        response = self.url_open(path or self.path, timeout=60, **kwargs)
        self.assertEqual(response.status_code, status, path)
        return response

    def _get_token(self, url):
        return self._get(url).xpath('//input[@name="csrf_token"]/@value')[0]

    def test_link_after_a_new_version(self):
        self.assertEqual(self._download().content, b'First edition')
        first = self.document.version_id
        self.document.version_ids = [(0, 0, self._create_file(b'Second edition', 'manual-2.pdf'))]
        self.assertEqual(self._download().content, b'Second edition')
        self.assertEqual(self._download(self.document._get_file_path(first)).content, b'First edition')
        other = self._create_document("Other")
        self._download(self.document._get_file_path(other.version_id), status=404)
        self.document.show_old_versions = False
        self._download(self.document._get_file_path(first), status=404)
        self.document.name = "Another title"
        self.assertEqual(self._download().content, b'Second edition', "The printed links still work")

    def test_going_back_to_an_earlier_version(self):
        """ The newer one has a mistake: it is not offered as if it was an older one. """
        first = self.document.version_id
        self.document.version_ids = [(0, 0, self._create_file(b'With a mistake', 'manual-2.pdf'))]
        wrong = self.document.version_id
        first.action_make_current()
        self.assertEqual(self._download().content, b'First edition')
        self._download(self.document._get_file_path(wrong), status=404)
        self.assertNotIn(self.document._get_file_path() + '/', self._download(self.document.website_url).text)
        self.authenticate('admin', 'admin')
        self.assertEqual(self._download(self.document._get_file_path(wrong)).content, b'With a mistake')

    def test_headers(self):
        self.env['ir.config_parameter'].set_str('myndaris_downloads.allowed_extensions', 'pdf, svg, html')
        document = self._create_document(file=self._create_file(filename="Catálogo de otoño.pdf"))
        response = self._download(document._get_file_path())
        self.assertEqual(response.headers['Content-Type'], 'application/pdf')
        self.assertTrue(response.headers['Content-Disposition'].startswith('attachment'))
        self.assertIn("filename*=UTF-8''Cat%C3%A1logo%20de%20oto%C3%B1o.pdf", response.headers['Content-Disposition'])
        response = self._download(document._get_file_path() + '?open=1')
        self.assertFalse(response.headers.get('Content-Disposition', '').startswith('attachment'))
        for filename in ('page.html', 'drawing.svg'):
            with self.subTest(filename=filename):
                document = self._create_document(file=self._create_file(b'<script>alert(1)</script>', filename))
                response = self._download(document._get_file_path() + '?open=1')
                self.assertEqual(response.headers['Content-Type'], 'application/octet-stream')
                self.assertTrue(response.headers['Content-Disposition'].startswith('attachment'))

    def test_hidden_documents(self):
        """ With a guessed number, nobody finds out that the document exists, nor its name. """
        now = fields.Datetime.now()
        hour = timedelta(hours=1)
        stream = BytesIO()
        Image.new('RGB', (600, 800), '#336699').save(stream, 'JPEG')
        other_website = self.env['website'].create({'name': "Other Website"})
        document = self._create_document("Secret Prices", cover=BinaryBytes(stream.getvalue()))
        paths = [f'/downloads/{document.id}', f'/downloads/x-{document.id}', document._get_file_path(),
                 document._get_file_path(document.version_id), f'/downloads/{document.id}/cover']
        response = self._download(paths[-1])
        self.assertEqual(Image.open(BytesIO(response.content)).size, (192, 256))
        self.assertEqual(Image.open(BytesIO(self._download(paths[-1] + '?size=big').content)).size, (600, 800))
        portal = new_test_user(self.env, 'downloads_portal', 'base.group_portal')
        for values in (
            {'is_published': False},
            {'is_published': True, 'date_from': now + hour},
            {'date_from': False, 'date_to': now - hour},
            {'date_to': False, 'website_id': other_website.id},
            {'website_id': False, 'active': False},
        ):
            document.write(values)
            for login in (None, portal.login):
                self.authenticate(login, login)
                for path in paths:
                    with self.subTest(values=values, login=login, path=path):
                        response = self._download(path, status=404)
                        self.assertTrue(response.url.endswith(path), "It is not sent to the address with its name")
                        self.assertNotIn("Secret Prices", response.text)
                self.assertNotIn("Secret Prices", self._get('/downloads?search=secret').text_content())
        self._download('/downloads/99999999999999999999/file', status=404)
        self._download('/downloads/0', status=404)

    def test_the_files_are_only_given_by_this_page(self):
        """ The general addresses of Odoo do not give the files nor the covers, not even the ones of a published one. """
        stream = BytesIO()
        Image.new('RGB', (600, 800), '#336699').save(stream, 'JPEG')
        self.document.write({'cover': BinaryBytes(stream.getvalue()), 'access': 'user'})
        version = self.document.version_id
        attachment = self.env['ir.attachment'].sudo().search([
            ('res_model', '=', version._name), ('res_field', '=', 'file'), ('res_id', '=', version.id)])
        self.assertTrue(attachment)
        for path in (f'/web/content/{version._name}/{version.id}/file', f'/web/content/{attachment.id}',
                     f'/web/content/{self.document._name}/{self.document.id}/cover'):
            with self.subTest(path=path):
                response = self.url_open(path, timeout=60)
                self.assertIn(response.status_code, (403, 404))
        response = self.url_open(f'/web/image/{self.document._name}/{self.document.id}/cover', timeout=60)
        if response.status_code == 200:
            self.assertNotEqual(Image.open(BytesIO(response.content)).size, (600, 800), "Only the placeholder")

    def test_customers(self):
        tag = self.env['res.partner.category'].create({'name': "Dealers"})
        child = self.env['res.partner.category'].create({'name': "Gold dealers", 'parent_id': tag.id})
        company = self.env['res.partner'].create({'name': "Example Dealer", 'is_company': True})
        portal = new_test_user(self.env, 'downloads_portal', 'base.group_portal')
        portal.partner_id.parent_id = company

        self.document.access = 'user'
        response = self._download()
        self.assertTrue(response.url.split('#')[0].endswith(self.document.website_url), "Back to the page, to sign in")
        self.assertIn('/web/login?redirect=', response.text)
        self.authenticate(portal.login, portal.login)
        self.assertEqual(self._download().content, b'First edition')

        self.document.access = 'form'
        page = self._get(self.document.website_url)
        self.assertEqual(page.xpath('//input[@name="name" or @name="company_name"]/@value'), [portal.name, company.name])

        self.document.write({'access': 'tag', 'access_tag_ids': [(6, 0, tag.ids)]})
        self.assertIn("only for some customers", self._download().text)
        self.assertEqual(self._get_names(self._get('/downloads')), ["Pump Manual"])
        self.document.hide_locked = True
        self._download(status=404)
        self._download(self.document.website_url, status=404)
        self.assertFalse(self._get_names(self._get('/downloads')))
        company.category_id = child
        self.assertEqual(self._download().content, b'First edition', "The tag of its company, below the chosen one")
        self.assertEqual(self._get_names(self._get('/downloads')), ["Pump Manual"])

    def test_users_of_another_company(self):
        """ On the website of a company, the customers and the managers of another one are normal visitors. """
        users = new_test_user(self.env, 'downloads_portal', 'base.group_portal') | new_test_user(
            self.env, 'downloads_manager', 'base.group_user,myndaris_downloads.group_downloads_manager')
        self.website.company_id = self.env['res.company'].create({'name': "Other Company"})
        self.document.website_id = self.website
        draft = self._create_document("Secret Draft", website_id=self.website.id, is_published=False)
        with_form = self._create_document("With Form", access='form')
        for user in users:
            self.authenticate(user.login, user.login)
            with self.subTest(user=user.login):
                self.assertEqual(self._get_names(self._get('/downloads')), ["Pump Manual", "With Form"])
                self._get(self.document.website_url)
                self.assertEqual(self._download().content, b'First edition')
                self._get(draft.website_url, status=404)
                self._download(draft._get_file_path(), status=404)
                page = self._get(with_form.website_url)
                self.assertIn("I agree that Other Company keeps", page.text_content())
                self.assertTrue(page.xpath('//input[@name="consent"]'))

    def test_form(self):
        self.website.myndaris_downloads_consent = "I agree that you call me."
        self.document.access = 'form'
        other = self._create_document("Other", access='form')
        url = self.document.website_url
        mails = self.env['mail.mail'].search_count([])
        Answer = self.env['myndaris.download.answer']
        Answer.search([]).unlink()
        self.authenticate(None, None)
        self.assertNotEqual(self._download().content, b'First edition')
        values = {'csrf_token': self._get_token(url), 'name': " Ana  Example ", 'email': 'Ana@Example.com',
                  'company_name': "Example Ltd", 'consent': '1'}

        self._download(f'{url}/form', status=400, data={**values, 'csrf_token': 'wrong'})
        for field, wrong in (('name', ''), ('email', 'ana'), ('consent', '')):
            page = self._get(f'{url}/form', data={**values, field: wrong})
            self.assertEqual(len(self._find(page, 'is-invalid')), 1, field)
            self.assertEqual(page.xpath('//input[@name="company_name"]/@value'), ["Example Ltd"])
        self._download(f'{url}/form', data={**values, 'myndaris_downloads_extra': 'x'})
        self.assertFalse(Answer.search([]))

        response = self._download(f'{url}/form', data=values)
        self.assertIn("Your document is ready", response.text)
        answer = Answer.search([])
        self.assertEqual(
            (answer.name, answer.email, answer.company_name, answer.consent_text, answer.document_ids, answer.company_id),
            ("Ana Example", 'ana@example.com', "Example Ltd", "I agree that you call me.", self.document,
             self.website.company_id))
        self._download(f'{url}/form', data=values)
        self.assertEqual(Answer.search([]), answer, "The button pressed twice")
        self.assertEqual(self._download().content, b'First edition')
        self._download(other._get_file_path())
        self.assertEqual(answer.document_ids, self.document | other, "The form is only asked once")
        self.assertEqual(self.env['mail.mail'].search_count([]), mails, "Nothing is sent to the written address")
        answer.unlink()
        self.assertNotEqual(self._download().content, b'First edition')

    def test_form_limit(self):
        self.document.access = 'form'
        url = self.document.website_url
        values = {'name': "Ana", 'email': 'ana@example.com', 'consent': '1'}
        with patch.object(limits, 'MAX_PER_VISITOR_HOUR', 2), patch.dict(limits._recent_visitors, clear=True):
            for text in ("Your document is ready", "Your document is ready", "We are receiving many forms"):
                self.authenticate(None, None)
                values['csrf_token'] = self._get_token(url)
                self.assertIn(text, self._download(f'{url}/form', data=values).text)

    def test_downloads_are_counted(self):
        self._download()
        self._download(headers={'Range': 'bytes=0-4'}, status=206)
        self.assertEqual(self.document.download_count, 2)
        # The rest of a file that is asked for in parts, the robots, the headers and the own team do not count.
        self._download(headers={'Range': 'bytes=5-8'}, status=206)
        self._download(headers={'User-Agent': 'Mozilla/5.0 (compatible; Googlebot/2.1)'})
        self.url_open(self.path, timeout=60, method='HEAD')
        self.authenticate('admin', 'admin')
        self._download()
        self.document.invalidate_recordset()
        self.assertEqual(self.document.download_count, 2)
        self.assertEqual(self.document.count_ids.mapped('count'), [1, 1], "Nobody waits for the total of the others")

    def test_upload(self):
        def upload(files, **values):
            return self.url_open('/myndaris_downloads/upload', timeout=60, data=values, files=[
                ('ufile', (filename, content, 'application/octet-stream')) for filename, content in files])

        files = [('pump_manual_v2.pdf', b'Manual'), ('virus.exe', b'Virus'), ('Lista de precios.xlsx', b'Prices')]
        category = self.env['myndaris.download.category'].create({'name': "Manuals"})
        new_test_user(self.env, 'downloads_portal', 'base.group_portal')
        self.document.access = 'form'
        self.authenticate('downloads_portal', 'downloads_portal')
        token = self._get_token(self.document.website_url)
        self.assertEqual(upload(files, csrf_token=token).status_code, 403)

        self.authenticate('admin', 'admin')
        self.assertEqual(upload(files).status_code, 400)
        token = self.url_open('/downloads', timeout=60).text.split('csrf_token: "', 1)[1].split('"', 1)[0]
        result = json.loads(upload(files, csrf_token=token, category_id=str(category.id)).content)
        self.assertEqual(result['created'], 2)
        self.assertEqual(len(result['errors']), 1)
        self.assertIn('virus.exe', result['errors'][0])
        manual, prices = category.document_ids.sorted('id')
        self.assertEqual((manual.name, manual.version_id.name, manual.state), ("Pump manual", '2', 'hidden'))
        self.assertEqual((prices.name, prices.file_type), ("Lista de precios", 'spreadsheet'))
