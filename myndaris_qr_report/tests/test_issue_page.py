import base64
import io
from unittest.mock import patch

from lxml import html
from PIL import Image

from odoo.tests import HttpCase, tagged
from odoo.tools import BinaryBytes, mute_logger

from odoo.addons.myndaris_qr_report.tests.common import QrReportCommon, make_double_photo, make_photo

CREDIT = 'Powered by Myndaris'


@tagged('post_install', '-at_install')
class TestIssuePage(HttpCase, QrReportCommon):

    def setUp(self):
        super().setUp()
        self.url = f'/issue/{self.point.code}'
        self.reports = self.env['myndaris.qr.report'].search([])

    def get(self, url=None):
        return self.url_open(url or self.url, timeout=60)

    def send(self, url=None, files=None, **values):
        """Send the form as a browser does."""
        page = html.fromstring(self.get().content)
        form = page.xpath('//form[@class="o_issue_form"]')[0]
        data = {field.get('name'): field.get('value', '') for field in form.xpath('.//input[@type="hidden"]')}
        return self.url_open(url or self.url, data={**data, **values}, files=files, timeout=60)

    def change_phone(self):
        """Another person, on the same Wi-Fi: a browser that has not been here before."""
        cookies = self.opener.cookies
        for cookie in list(cookies):
            if cookie.name == 'session_id':
                cookies.clear(cookie.domain, cookie.path, cookie.name)

    def new_report(self):
        report = self.env['myndaris.qr.report'].search([]) - self.reports
        self.assertEqual(len(report), 1)
        return report

    def assertNothingSaved(self):
        self.assertEqual(self.env['myndaris.qr.report'].search([]), self.reports)

    def test_page_only_shows_the_public_name(self):
        response = self.get()
        self.assertEqual(response.status_code, 200)
        self.assertIn("Coffee machine, 2nd floor", response.text)
        self.assertIn("Does not work", response.text)
        self.assertIn("In case of danger", response.text)
        for text in ('SN-SECRET-77', 'Building team', 'technician', CREDIT):
            self.assertNotIn(text, response.text)
        self.assertEqual(response.headers['Cache-Control'], 'no-store')
        self.assertIn('noindex', response.headers['X-Robots-Tag'])

    def test_unknown_closed_and_archived(self):
        with mute_logger('odoo.http'):
            unknown = self.get('/issue/AAAAAAAAAAAAAAAAAAAAAA')
            self.assertEqual(unknown.status_code, 404)
            self.assertEqual(self.get('/issue/1').status_code, 404)
            self.assertEqual(self.get('/issue/status/' + 'A' * 32).status_code, 404)
        self.point.opening = 'off'
        closed = self.get()
        self.assertEqual(closed.status_code, 200)
        self.assertNotIn('<form', closed.text)
        self.assertNotIn("Coffee machine", closed.text)
        self.point.write({'opening': 'open', 'active': False})
        with mute_logger('odoo.http'):
            self.assertEqual(self.get().status_code, 404)

    def test_send_and_follow(self):
        response = self.send(
            problem=f'option-{self.broken.id}', details="Water on the floor <b>now</b>", contact_name="Ann",
            contact_email="Ann@Example.com", contact_phone="+34 600 000 000")
        report = self.new_report()
        self.assertIn(report._get_status_path(), response.url)
        self.assertIn("Thank you!", response.text)
        self.assertNotIn("Ann", response.text)
        self.assertEqual(report.contact_email, 'ann@example.com')
        self.assertEqual(report.details, "Water on the floor <b>now</b>")
        self.assertEqual(report.create_uid, self.env.ref('base.user_root'))
        self.assertTrue(report.visitor_hash)
        self.assertNotIn('127.0.0.1', report.visitor_hash)
        self.finish(report.request_id)
        status = self.get(report._get_status_path())
        self.assertIn("It is solved", status.text)
        self.assertNotIn("Water on the floor", status.text)

    def test_reported_problem_is_offered(self):
        self.assertNotIn("Already reported here", self.get().text)
        request = self.report(self.broken, details="Private words", contact_name="Ann").request_id
        self.reports = self.env['myndaris.qr.report'].search([])
        page = self.get()
        self.assertIn("Already reported here", page.text)
        self.assertIn("It happens to me too", page.text)
        for text in ("Private words", "Ann", request.name):
            self.assertNotIn(text, page.text)
        self.send(problem=f'option-{self.broken.id}')
        self.assertTrue(self.new_report().me_too)
        self.assertEqual(self.new_report().request_id, request)

    def test_wrong_data(self):
        other_kind = self.env['myndaris.qr.kind'].create(
            {'name': "Other", 'option_ids': [(0, 0, {'name': "Foreign option"})]})
        option = f'option-{self.broken.id}'
        for values, message in [
            ({}, "Choose what the problem is."),
            ({'problem': f'option-{other_kind.option_ids.id}'}, "Choose what the problem is."),
            ({'problem': 'option-99999999999999999999'}, "Choose what the problem is."),
            ({'problem': 'other', 'details': "  "}, "Tell us in a few words"),
            ({'problem': option, 'contact_email': "ann@example"}, "Check the email address"),
            ({'problem': option, 'contact_email': "a@example.com, b@example.com"}, "Check the email address"),
            ({'problem': option, 'contact_phone': "call me"}, "Check the phone number"),
        ]:
            with self.subTest(values=values):
                self.assertIn(message, self.send(**values).text)
        self.assertNothingSaved()

    def test_contact_is_not_asked(self):
        self.point.contact_mode = 'no'
        self.assertNotIn('contact_email', self.get().text)
        self.send(problem='other', details="Broken", contact_name="Ann", contact_email="ann@example.com")
        report = self.new_report()
        self.assertFalse(report.contact_name or report.contact_email)

    def test_photos_are_drawn_again(self):
        exif = Image.Exif()
        exif[0x010F] = "SecretCamera"
        exif[0x0112] = 6  # turned to the right
        photo = make_photo((2400, 1200), exif=exif)
        self.assertIn(b'SecretCamera', photo)
        self.send(problem=f'option-{self.broken.id}', files=[
            ('photos', ('a.jpg', photo, 'image/jpeg')),
            ('photos', ('b.png', make_photo(image_format='PNG'), 'image/png')),
        ])
        report = self.new_report()
        self.assertEqual(len(report.photo_ids), 2)
        attachment = report.photo_ids.sorted('id')[0]
        self.assertEqual((attachment.res_model, attachment.res_id), ('maintenance.request', report.request_id.id))
        self.assertEqual(attachment.mimetype, 'image/jpeg')
        self.assertFalse(attachment.public)
        data = self.read(attachment)
        self.assertNotIn(b'SecretCamera', data)
        image = Image.open(io.BytesIO(data))
        self.assertEqual(image.size, (800, 1600))
        self.assertFalse(image.getexif())

    def read(self, attachment):
        return attachment.raw.content

    def test_files_that_are_not_photos(self):
        option = f'option-{self.broken.id}'
        script = [('photos', ('a.jpg', b'<script>alert(1)</script>', 'image/jpeg'))]
        gif = [('photos', ('a.gif', make_photo(image_format='GIF'), 'image/gif'))]
        many = [('photos', (f'{number}.jpg', make_photo((20, 20)), 'image/jpeg')) for number in range(4)]
        for files, message in [(script, "is not a photo"), (gif, "is not a photo"), (many, "at most 3 photos")]:
            with self.subTest(message=message):
                self.assertIn(message, self.send(problem=option, files=files).text)
        self.assertNothingSaved()

    def test_abuse(self):
        option = f'option-{self.broken.id}'
        self.assertIn("Thank you!", self.send(problem=option, confirm_subject="Buy").text)
        self.assertNothingSaved()
        with mute_logger('odoo.http'):
            self.assertEqual(self.send(problem=option, csrf_token='wrong').status_code, 400)
        self.assertNothingSaved()
        for __ in range(5):
            self.send(problem=option)
        with self.assertLogs('odoo.addons.myndaris_qr_report', 'WARNING'):
            self.assertIn("many reports in a short time", self.send(problem=option).text)
        self.assertEqual(len(self.env['myndaris.qr.report'].search([]) - self.reports), 5)
        self.point.invalidate_recordset()
        self.assertTrue(self.point.was_refused)
        self.assertEqual(self.point.refused_reason, 'visitor')

    def test_many_people_on_the_same_wifi(self):
        for __ in range(7):
            self.change_phone()
            self.assertIn("Thank you!", self.send(problem=f'option-{self.broken.id}').text)
        reports = self.env['myndaris.qr.report'].search([]) - self.reports
        self.assertEqual(len(set(reports.mapped('visitor_hash'))), 7)
        self.assertEqual(len(set(reports.mapped('network_hash'))), 1)

    def test_wrong_files_are_limited(self):
        option = f'option-{self.broken.id}'
        files = [('photos', ('a.jpg', b'not a photo', 'image/jpeg'))]
        with patch('odoo.addons.myndaris_qr_report.models.report_point.MAX_VISITOR_WRONG_FILES_HOUR', 2):
            for __ in range(2):
                self.assertIn("is not a photo", self.send(problem=option, files=files).text)
            with self.assertLogs('odoo.addons.myndaris_qr_report', 'WARNING'):
                self.assertIn("many reports in a short time", self.send(problem=option, files=files).text)
        self.assertNothingSaved()

    def test_photos_are_only_drawn_when_all_are_photos(self):
        good, wrong = ('photos', ('a.jpg', make_photo(), 'image/jpeg')), ('photos', ('b.jpg', b'text', 'image/jpeg'))
        with patch('odoo.addons.myndaris_qr_report.controllers.main.clean_photo') as clean:
            self.assertIn("is not a photo", self.send(problem=f'option-{self.broken.id}', files=[good, good, wrong]).text)
        clean.assert_not_called()

    def test_photo_with_two_pictures(self):
        files = [('photos', ('a.jpg', make_double_photo(), 'image/jpeg'))]
        self.assertEqual(self.send(problem=f'option-{self.broken.id}', files=files).status_code, 200)
        self.assertEqual(len(self.new_report().photo_ids), 1)

    def test_new_code_is_not_shown_to_whoever_has_the_old_link(self):
        self.send(problem=f'option-{self.broken.id}')
        report = self.new_report()
        self.assertIn(self.url, self.get(report._get_status_path()).text)
        self.point.action_new_code()
        page = self.get(report._get_status_path())
        self.assertEqual(page.status_code, 200)
        self.assertNotIn(self.point.code, page.text)
        self.assertNotIn("Report another problem here", page.text)
        with mute_logger('odoo.http'):
            self.assertEqual(self.get().status_code, 404)

    def test_same_form_twice(self):
        for __ in range(2):
            self.send(problem=f'option-{self.broken.id}', submission_key='the-same-key')
        self.new_report()

    def test_forget_contact(self):
        response = self.send(problem=f'option-{self.broken.id}', contact_name="Ann", contact_phone="600 000 000")
        report = self.new_report()
        form = html.fromstring(response.content).xpath('//form[@class="o_issue_forget"]')[0]
        token = form.xpath('.//input[@name="csrf_token"]/@value')[0]
        response = self.url_open(form.get('action'), data={'csrf_token': token}, timeout=60)
        self.assertEqual(response.status_code, 200)
        report.invalidate_recordset()
        self.assertFalse(report.contact_name or report.contact_phone)
        self.assertNotIn('o_issue_forget', response.text)

    def test_credit_and_privacy(self):
        self.company.write({'myndaris_qr_credit': True, 'myndaris_qr_privacy_url': 'https://www.example.com/privacy'})
        page = html.fromstring(self.get().content)
        credit = page.xpath(f'//a[normalize-space()="{CREDIT}"]')
        self.assertEqual(len(credit), 1)
        self.assertEqual(credit[0].get('href'), 'https://myndaris.com/')
        self.assertEqual(credit[0].get('rel'), 'nofollow noopener')
        self.assertTrue(page.xpath('//a[@href="https://www.example.com/privacy"]'))

    def test_logo(self):
        self.company.logo = BinaryBytes(make_photo((1520, 304), image_format='PNG'))
        logo = html.fromstring(self.get().content).xpath('//header//img/@src')[0]
        self.assertTrue(logo.startswith('data:image/png;base64,'))
        self.assertEqual(Image.open(io.BytesIO(base64.b64decode(logo.partition(',')[2]))).size, (380, 76))

    def test_language(self):
        self.env['res.lang']._activate_lang('es_ES')
        self.point.with_context(lang='es_ES').name = "Cafetera"
        self.assertNotIn("Cafetera", self.get().text)
        self.point.lang = 'es_ES'
        page = self.get()
        self.assertIn("Cafetera", page.text)
        self.assertIn('lang="es-ES"', page.text)
        self.assertNotIn("Cafetera", self.get(self.url + '?lang=en_US').text)
        self.assertEqual(self.get(self.url + '?lang=xx_XX').status_code, 200)
