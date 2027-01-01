import io
from unittest.mock import patch

from lxml import html
from PIL import Image

from odoo.tests import HttpCase, tagged

from ..controllers import main
from ..controllers.photo import clean_photo
from .common import TEXT, TestimonialMixin

CREDIT = '<a class="text-reset" href="https://myndaris.com/" target="_blank" rel="nofollow noopener">Powered by Myndaris</a>'


@tagged('post_install', '-at_install')
class TestTestimonialPages(TestimonialMixin, HttpCase):

    def setUp(self):
        super().setUp()
        main._recent_visitors.clear()

    def url_open(self, url, *args, timeout=60, **kwargs):
        return super().url_open(url, *args, timeout=timeout, **kwargs)

    def _open(self, url, status=200):
        response = self.url_open(url)
        self.assertEqual(response.status_code, status)
        return response.text

    def _post(self, page, url, data=None, **kwargs):
        """ Send a form of a page that is already open. """
        token = html.fromstring(page).xpath('//input[@name="csrf_token"]/@value')[0]
        return self.url_open(url, data={'csrf_token': token, **(data or {})}, **kwargs)

    def _write(self, url='/testimonials/write', files=None, **values):
        data = {'name': "Jane Doe", 'text': TEXT, 'rating': '5', 'can_publish': '1', **values}
        return self._post(self._open(url), url if url.endswith('write') else f'{url}/save', data, files=files)

    def test_open_form(self):
        response = self._write(email="jane@example.com")
        testimonial = self.Testimonial.search([])
        self.assertIn(f'/testimonials/testimonial/{testimonial.id}?saved=1', response.url)
        self.assertIn(f'token={testimonial._get_token()}', response.text, "The person keeps the link")
        self.assertEqual(
            (testimonial.origin, testimonial.state, testimonial.is_verified, testimonial.text, testimonial.email),
            ('form', 'new', False, TEXT, "jane@example.com"))
        self.assertIn(self.company.name, testimonial.permission_text)
        self.assertTrue(testimonial.activity_ids.filtered(lambda a: a.user_id == self.env.ref('base.user_admin')))
        self.assertNotIn("They listened to us", self._open('/testimonials'), "It has to be reviewed first")
        self.assertFalse(self.env['mail.mail'].search([('email_to', 'ilike', 'jane@example.com')]))

    def test_open_form_off(self):
        self.website.myndaris_testimonial_open_form = False
        self.assertTrue(self.url_open('/testimonials/write').url.endswith('/testimonials'))
        self.assertNotIn('/testimonials/write', self._open('/testimonials'))

    def test_open_form_errors(self):
        for values in ({'name': ""}, {'text': "Good"}, {'email': "jane"}):
            self.assertIn('is-invalid', self._write(**values).text, str(values))
        self._write(myndaris_testimonial_extra="I am a robot")
        self.assertFalse(self.Testimonial.search([]))
        response = self.url_open('/testimonials/write', data={'name': "Jane Doe", 'text': TEXT})
        self.assertEqual(response.status_code, 400, "Without the security token")

    def test_open_form_limits(self):
        self.website.myndaris_testimonial_hour_limit = 1
        self._write()
        self.assertIn("try again in one hour", self._write().text)
        self.assertEqual(self.Testimonial.search_count([]), 1)
        self.website.myndaris_testimonial_hour_limit = 1000
        main._recent_visitors.clear()
        self._write()
        for times in main._recent_visitors.values():
            times[:] = times * main.MAX_PER_VISITOR_HOUR
        self.assertIn("try again in one hour", self._write().text)
        self.assertEqual(self.Testimonial.search_count([]), 2)

    def test_photo_is_the_last_check(self):
        photo = {'files': {'photo': ('me.jpg', self._create_image())}, 'can_use_photo': '1'}
        with patch.object(main, 'clean_photo', side_effect=clean_photo) as clean:
            self._write(myndaris_testimonial_extra="I am a robot", **photo)
            self._write(name="", **photo)
            self.website.myndaris_testimonial_hour_limit = 1
            self._write()
            self.assertIn("try again in one hour", self._write(**photo).text)
            self.website.myndaris_testimonial_hour_limit = 1000
            main._recent_visitors.clear()
            self._write(name="")
            for times in main._recent_visitors.values():
                times[:] = times * main.MAX_TRIES_PER_VISITOR_HOUR
            self.assertIn("try again in one hour", self._write(**photo).text, "The mistakes count too")
            self.assertFalse(clean.called)
            main._recent_visitors.clear()
            self._write(**photo)
            self.assertEqual(clean.call_count, 1)
        self.assertEqual(self.Testimonial.search_count([]), 2)

    def test_private_link(self):
        ask = self._ask(is_customer_confirmed=True)
        url = f'/testimonials/request/{ask.id}'
        self._open(url, 404)
        self._open(f'{url}?token=wrong', 404)
        response = self.url_open(f'{url}?token={ask._get_token()}')
        self.assertNotIn('token=', response.url)
        self.assertEqual(ask.state, 'sent', "Opening it changes nothing")
        self.assertIn('value="Jane Doe"', response.text)
        self.assertIn('no-store', response.headers['Cache-Control'])
        self._write(url)
        testimonial = ask.testimonial_ids
        self.assertEqual((testimonial.is_verified, ask.state), (True, 'answered'))
        self._write(url, text="I have changed my mind about the garden.")
        self.assertEqual(ask.testimonial_ids, testimonial, "There is only one for each request")
        self.assertEqual(testimonial.text, "I have changed my mind about the garden.")
        page = self._open(url)
        self.assertIn(f'action="{url}/save"', page)
        self._post(page, html.fromstring(page).xpath('//details/form/@action')[0])
        self.assertEqual((testimonial.state, testimonial.text, testimonial.withdrawn_by), ('withdrawn', False, 'person'))
        page = self._open(url)
        self.assertIn("You have withdrawn your testimonial", page)
        self.assertIn("with your email, for 12 months", page)
        self.website.myndaris_testimonial_retention_months = 1
        self._write(url)
        testimonial.action_withdraw()
        page = self._open(url)
        self.assertIn("We have withdrawn your testimonial", page)
        self.assertIn("with your email, for 1 month,", page)
        self.assertIn("the data is deleted after 1 month.", page)

    def test_private_link_of_another(self):
        testimonial = self._create_testimonial()
        self._write()
        page = self._open('/testimonials/write')
        for action in ('save', 'withdraw'):
            self._post(page, f'/testimonials/testimonial/{testimonial.id}/{action}', {'name': "Thief", 'text': TEXT})
        self.assertEqual((testimonial.state, testimonial.name), ('published', "Jane Doe"))
        self._open(f'/testimonials/testimonial/{2 ** 40}', 404)

    def test_decline(self):
        ask = self._ask()
        page = self._open(f'/testimonials/request/{ask.id}?token={ask._get_token()}&decline=1')
        self.assertEqual(ask.state, 'sent', "It needs the button")
        self._post(page, f'/testimonials/request/{ask.id}/decline')
        self.assertEqual(ask.state, 'declined')
        self.assertTrue(self.partner.myndaris_testimonial_optout)
        self._write(f'/testimonials/request/{ask.id}')
        self.partner.myndaris_testimonial_optout = False
        page = self._open(f'/testimonials/request/{ask.id}?decline=1')
        self._post(page, f'/testimonials/request/{ask.id}/decline')
        self.assertEqual(ask.state, 'answered', "The testimonial is still there")
        self.assertTrue(self.partner.myndaris_testimonial_optout)

    def test_photo(self):
        photo = self._create_image()
        self.assertIn(b'SecretCamera', photo)
        url = '/testimonials/write'
        self.assertIn('is-invalid', self._write(files={'photo': ('me.jpg', photo)}).text, "It needs the permission")
        self.assertIn('is-invalid', self._write(files={'photo': ('me.jpg', b'<svg/>')}, can_use_photo='1').text)
        self._write(url, files={'photo': ('me.jpg', photo)}, can_use_photo='1')
        testimonial = self.Testimonial.search([])
        photo_url = f'/testimonials/{testimonial.id}/photo'
        saved = self.url_open(photo_url)
        self.assertEqual(saved.status_code, 200, "The author sees it")
        self.assertNotIn(b'SecretCamera', saved.content)
        self.assertEqual(Image.open(io.BytesIO(saved.content)).size, (512, 256))
        self.opener.cookies.clear()
        self._open(photo_url, 404)
        testimonial.action_publish()
        self._open(photo_url)
        testimonial.can_use_photo = False
        self._open(photo_url, 404)

    def test_clean_photo(self):
        for image_format in ('JPEG', 'PNG'):
            self.assertTrue(clean_photo(self._create_image(40, 40, image_format)), image_format)
        for mode in ('1', 'L', 'LA', 'P', 'RGBA'):
            output = io.BytesIO()
            Image.new('RGB', (900, 600), '#2F7D5B').convert(mode).save(output, 'PNG')
            self.assertTrue(clean_photo(output.getvalue()), mode)
        with patch('odoo.addons.myndaris_testimonials.controllers.photo.MAX_PHOTO_PIXELS', 100):
            self.assertFalse(clean_photo(self._create_image(40, 40)))
        for data in (b'', b'GIF89a', b'<svg xmlns="http://www.w3.org/2000/svg"/>', self._create_image()[:60]):
            self.assertFalse(clean_photo(data))

    def test_page(self):
        empty = self._open('/testimonials')
        self.assertIn("There are no testimonials yet", empty)
        self.assertNotIn("At this moment", empty)
        first = self._create_testimonial(name="Jane Doe", rating='5')
        second = self._create_testimonial(name="John Smith", rating='2', text="It was <b>late</b> and expensive.")
        second.tag_ids = self.tag
        first.answer = "Thank you for your words"
        page = self._open('/testimonials')
        for text in ("Jane Doe", "John Smith", "Thank you for your words", "&lt;b&gt;late&lt;/b&gt;", "3.5",
                     "How we check the testimonials", "From our website form"):
            self.assertIn(text, page)
        self.assertNotIn('<strong>Source:', page)
        self.assertNotIn('Review"', page, "Without review data for the search engines")
        self.assertNotIn("By invitation", page)
        self._create_invited(rating='3')
        self.assertEqual(self._open('/testimonials').count("By invitation"), 2, "The label and its explanation")
        for query, name, other in (
                (f'?tag={self.tag.id}', "John Smith", "Jane Doe"), ('?stars=5', "Jane Doe", "John Smith")):
            page = self._open(f'/testimonials{query}')
            self.assertIn(name, page)
            self.assertNotIn(other, page)
        for query in ('?tag=x&stars=9&order=zzz', '?tag=99999999999999', '/page/99'):
            self._open(f'/testimonials{query}')

    def test_menu(self):
        self.website.myndaris_testimonial_open_form = False
        menu = self.env['website.menu'].search([('url', '=', '/testimonials'), ('website_id', '=', self.website.id)])
        link = 'href="/testimonials"'
        self.assertTrue(menu)
        self.assertNotIn(link, self._open('/'), "There is nothing to see yet")
        testimonial = self._create_testimonial()
        self.assertIn(link, self._open('/'))
        testimonial._hide('offensive')
        self.assertNotIn(link, self._open('/'))
        self.website.myndaris_testimonial_open_form = True
        self.assertIn(link, self._open('/'))

    def test_credit(self):
        self._create_testimonial()
        pages = ['/testimonials', '/testimonials/write']
        for url in [*pages, '/testimonials/block']:
            self.assertNotIn('Myndaris<', self._open(url))
        self.website.myndaris_testimonial_credit = True
        for url in pages:
            self.assertEqual(self._open(url).count(CREDIT), 1)
        self.assertNotIn(CREDIT, self._open('/testimonials/block'), "Only once per page")

    def test_block(self):
        url = '/testimonials/block?design=%s&tags=%s&limit=%s'
        self.assertFalse(self._open(url % ('cards', '', 6)).strip(), "Visitors see nothing when it is empty")
        self._create_testimonial(name="Jane Doe").tag_ids = self.tag
        self._create_testimonial(name="John Smith", rating='1')
        for design in main.DESIGNS:
            page = self._open(url % (design, '', 6))
            self.assertIn(f'o_myndaris_testimonials_{design}_design', page)
            self.assertIn('href="/testimonials"', page, "There is always a link to all of them")
        page = self._open(url % ('wall', self.tag.id, 6))
        self.assertIn("Jane Doe", page)
        self.assertNotIn("John Smith", page)
        for tags, limit in (('x,-1,99999999999999999999,²', 'x'), (',', '-1'), ('', '999999')):
            self._open(url % ('zzz', tags, limit))
        self.authenticate('admin', 'admin')
        self.assertIn("Your testimonials will appear here", self._open(url % ('cards', 99999999, 6)))
