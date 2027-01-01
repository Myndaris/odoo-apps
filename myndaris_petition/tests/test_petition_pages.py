import csv
import io
from datetime import timedelta

from lxml import html

from odoo.addons.myndaris_petition.controllers import main
from odoo.addons.myndaris_petition.models import website
from odoo.tests import HttpCase, new_test_user, tagged

from .common import PetitionMixin


@tagged('post_install', '-at_install')
class TestPetitionPages(PetitionMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.draft = cls.env['myndaris.petition'].create({'name': "Secret Plan"})

    def setUp(self):
        super().setUp()
        main._recent_signatures.clear()
        website._limit_warnings.clear()

    def url_open(self, url, *args, timeout=60, **kwargs):
        return super().url_open(url, *args, timeout=timeout, **kwargs)

    def _open(self, url, data=None, status=200):
        response = self.url_open(url, data=data)
        self.assertEqual(response.status_code, status, url)
        self.env.invalidate_all()
        return html.fromstring(response.content)

    def _find(self, page, class_name):
        return page.xpath('//*[contains(concat(" ", normalize-space(@class), " "), " %s ")]' % class_name)

    def _submit(self, page, action, **values):
        """ Send the form of the page whose address ends like that, as a browser would do. """
        form, = [form for form in page.forms if form.action.partition('#')[0].endswith(action)]
        data = {**dict(form.form_values()), **values}
        return self._open('/' + form.action.split('/', 3)[3] if '://' in form.action else form.action, data)

    def _fill_in(self, petition=None, **values):
        petition = petition or self.petition
        return self._submit(self._open(petition.website_url), '/sign', **{
            'name': "Jane Doe", 'email': "jane@example.com", 'consent': '1', **values})

    def _get_names(self, url):
        return [card.xpath('.//h2')[0].text_content().strip() for card in self._find(self._open(url), 'o_myndaris_petition_card')]

    def _get_link(self, signature):
        return '/' + signature._get_link().split('/', 3)[3]

    def test_list(self):
        self.assertEqual(self._get_names('/petitions'), [self.petition.name])
        self.assertFalse(self._find(self._open('/petitions'), 'o_myndaris_petitions_filter'), "All of them are open")
        self.env['myndaris.petition'].create([
            {'name': "Won", 'state': 'victory', 'is_published': True},
            {'name': "Over", 'state': 'closed', 'is_published': True},
        ])
        self.assertEqual(self._get_names('/petitions')[0], self.petition.name, "The open ones go first")
        self.assertEqual(len(self._find(self._open('/petitions'), 'o_myndaris_petitions_filter')), 4)
        self.assertEqual(self._get_names('/petitions?status=victory'), ["Won"])
        self.assertEqual(len(self._get_names('/petitions?status=anything')), 3)

    def test_empty_list(self):
        self.petition.unlink()
        self.assertNotIn("Create your first petition", self._open('/petitions').text_content())
        self.authenticate('admin', 'admin')
        self.assertEqual(self._get_names('/petitions'), [self.draft.name])
        self.draft.unlink()
        self.assertIn("Create your first petition", self._open('/petitions').text_content())

    def test_who_sees_the_petition(self):
        self.assertIn(self.url_open(self.draft.website_url).status_code, (403, 404))
        self.petition.website_id = self.env['website'].create({'name': "Other Website"})
        self.assertIn(self.url_open(self.petition.website_url).status_code, (403, 404))
        self.assertFalse(self._get_names('/petitions'))
        self.authenticate('admin', 'admin')
        self.assertIn("Unpublished", self._open(self.draft.website_url).text_content())

    def test_petition_page(self):
        self.petition.write({'offline_count': 7, 'date_close': self.petition._get_today() + timedelta(days=9)})
        self._sign("one@example.com", name="Shown <b>Person</b>", city="Valencia", comment="<script>alert(1)</script>",
                   is_public=True).show_comment = True
        self._sign("two@example.com", name="Discreet Person", comment="Not shown")
        self._sign("three@example.com", name="Third Person", comment="To review", is_public=True)
        response = self.url_open(self.petition.website_url).text
        self.assertNotIn("<script>alert(1)", response)
        self.assertNotIn("<b>Person", response)
        page = html.fromstring(response)
        self.assertEqual(self._find(page, 'o_myndaris_petition_number')[0].get('data-count'), '10')
        text = self._find(page, 'o_myndaris_petition')[0].text_content()
        for expected in ("Goal reached", "9 days left", "Shown <.", "Valencia", "Third P.", "The City Council", "Green Neighbours"):
            self.assertIn(expected, text)
        for secret in ("Discreet", "Not shown", "To review", "example.com"):
            self.assertNotIn(secret, text)
        self.assertEqual(page.xpath('//meta[@name="description"]/@content'), ["Shade for everybody."])
        self.assertFalse(page.xpath('//form//input[@checked]'), "No box is ticked beforehand")

    def test_sign(self):
        page = self._fill_in(name="  Jane   Doe ", city="Valencia", wants_news='1')
        self.assertIn("jane@example.com", page.text_content())
        signature = self.petition.signature_ids
        self.assertEqual((signature.name, signature.city, signature.wants_news, signature.is_public),
                         ("Jane Doe", "Valencia", True, False))
        self.assertEqual(signature.website_id, self.website)
        page = self._open(self._get_link(signature))
        self.assertEqual(signature.state, 'pending', "Some mail programs open the links to check them")
        self.assertIn("Confirm your signature", page.text_content())
        page = self._submit(page, '/confirm', name="Jane Roe", is_public='1')
        self.assertEqual((signature.state, signature.name, signature.is_public), ('confirmed', "Jane Roe", True))
        self.assertIn("Thank you, Jane Roe", page.text_content())
        self.assertEqual(self._find(page, 'o_myndaris_petition_number')[0].get('data-count'), '1')
        links = [link.get('href') for link in self._find(page, 'o_myndaris_petition_share')[0].xpath('.//a')]
        self.assertEqual(len(links), 5)
        self.assertTrue(all(self.petition.website_url.strip('/').replace('/', '%2F') in link for link in links))
        self.assertFalse(any('token' in link or 'signature%2F' in link for link in links))

    def test_public_name_is_the_one_that_was_agreed(self):
        self._submit(self._open(self.petition.website_url), '/sign', **{
            'name': "Jane Doe", 'email': "jane@example.com", 'consent': '1', 'is_public': 'initial'})
        signature = self.petition.signature_ids
        page = self._open(self._get_link(signature))
        self.petition.signer_display = 'full'
        self._submit(page, '/confirm')
        self.assertEqual((signature.state, signature.public_name_mode), ('confirmed', 'initial'))
        signers, = self._find(self._open(self.petition.website_url), 'o_myndaris_petition_signers')
        self.assertIn("Jane D.", signers.text_content())
        self.assertNotIn("Jane Doe", signers.text_content())
        # The page of the signer goes on saying the same, until the box is ticked again.
        page = self._open(self._get_link(signature))
        self.assertIn('as "Jane D."', page.text_content())
        page = self._submit(page, '/save', wants_news='1')
        self.assertEqual((signature.public_name_mode, signature.wants_news), ('initial', True))
        page = self._submit(page, '/save', is_public='')
        self.assertFalse(signature.is_public or signature.public_name_mode)
        self.assertIn("Show my full name", page.text_content())
        self._submit(page, '/save', is_public=page.xpath('//input[@name="is_public"]/@value')[0])
        self.assertEqual(signature.public_name_mode, 'full')
        signers, = self._find(self._open(self.petition.website_url), 'o_myndaris_petition_signers')
        self.assertIn("Jane Doe", signers.text_content())

    def test_form_says_what_is_shown(self):
        def get_text():
            return ' '.join(self._find(self._open(self.petition.website_url), 'o_myndaris_petition_form')[0].text_content().split())
        text = get_text()
        for expected in ("My city is shown too, and my comment if the organizer chooses it.", "if you tick the box below",
                         "Your name and your comment are only shown", "The data is deleted 12 months after"):
            self.assertIn(expected, text)
        self.petition.write({'ask_comment': False, 'signer_display': 'full', 'retention_months': 0})
        text = get_text()
        for expected in ("Show my full name", "My city is shown too.", "Your name is only shown", "is kept until the organizer deletes it"):
            self.assertIn(expected, text)
        self.assertNotIn("comment", text)
        self.petition.write({'city_mode': 'hidden', 'ask_comment': True, 'retention_months': 1})
        text = get_text()
        self.assertIn("My comment is shown too, if the organizer chooses it.", text)
        self.assertIn("The data is deleted 1 month after", text)
        self.assertNotIn("city", text)

    def test_visitor_of_another_company(self):
        visitor = new_test_user(self.env, login='petition_visitor', groups='base.group_portal')
        employee = new_test_user(self.env, login='petition_employee', groups='base.group_user')
        self.website.company_id = self.env['res.company'].create({'name': "Other Company"})
        self.petition.website_id = self.website
        self.env['myndaris.petition.news'].create({'petition_id': self.petition.id, 'name': "We have met the mayor"})
        for user in (visitor, employee):
            self.assertNotIn(self.website.company_id, user.company_ids)
            self.authenticate(user.login, user.login)
            self.assertEqual(self._get_names('/petitions'), [self.petition.name])
            self.assertIn("We have met the mayor", self._open(self.petition.website_url).text_content())
            self._fill_in(email=f"{user.login}@example.com")
            self.assertIn(self.url_open(self.draft.website_url).status_code, (403, 404))
        self.assertEqual(len(self.petition.signature_ids), 2)

    def test_change_and_withdraw(self):
        signature = self._sign("jane@example.com", comment="Shade", is_public=True, wants_news=True)
        signature.show_comment = True
        page = self._open(self._get_link(signature))
        page = self._submit(page, '/save', is_public='')
        self.assertIn("Your changes have been saved", page.text_content())
        self.assertEqual((signature.is_public, signature.show_comment, signature.wants_news), (False, False, True))
        page = self._submit(page, '/withdraw')
        self.assertIn("has been withdrawn", page.text_content())
        self.assertFalse(signature.exists())
        self.assertTrue(self._fill_in() is not None and self.petition.signature_ids, "The person can sign again")

    def test_signature_of_another_person(self):
        signature = self._sign("jane@example.com")
        url = f'/petitions/signature/{signature.id}'
        self.assertIn("already confirmed your signature with another email", self._open(url, status=404).text_content())
        self._open(f'{url}?token=invented', status=404)
        self._open('/petitions/signature/99999999999?token=invented', status=404)
        csrf_token = self._open(self.petition.website_url).xpath('//input[@name="csrf_token"]/@value')[0]
        for action in ('withdraw', 'save', 'confirm'):
            self._open(f'{url}/{action}', {'csrf_token': csrf_token}, status=404)
        self.assertEqual(signature.exists().name, "Jane Doe Smith")

    def test_errors(self):
        self.petition.city_mode = 'required'
        page = self._fill_in(name="www.example.com", email="nobody", consent='', comment="My reasons")
        fields = {item.get('name') for item in self._find(page, 'is-invalid')}
        self.assertEqual(fields, {'name', 'email', 'city', 'consent'})
        self.assertIn("My reasons", page.xpath('//textarea')[0].text_content())
        page = self._fill_in(name="Call +34 600 000 000", city="Valencia")
        self.assertEqual({item.get('name') for item in self._find(page, 'is-invalid')}, {'name'})
        for city in ("www.example.com", "Call 600 000 000"):
            page = self._fill_in(city=city)
            self.assertEqual({item.get('name') for item in self._find(page, 'is-invalid')}, {'city'})
            self.assertIn("only your city", page.text_content())
        self.assertFalse(self.petition.signature_ids)
        self._fill_in(city="46001 Valencia")
        self.assertEqual(self.petition.signature_ids.city, "46001 Valencia")

    def test_fields_that_are_not_asked(self):
        self.petition.write({'city_mode': 'hidden', 'ask_comment': False, 'signer_display': 'none'})
        page = self._open(self.petition.website_url)
        self.assertFalse(page.xpath('//*[@name="city" or @name="comment" or @name="is_public"]'))
        self._fill_in(city="Valencia", comment="Text", is_public='1')
        signature = self.petition.signature_ids
        self.assertFalse(signature.city or signature.comment or signature.is_public)

    def test_robots(self):
        page = self._fill_in(myndaris_petition_extra="https://spam.example.com")
        self.assertIn("check your email", page.text_content())
        self.assertFalse(self.petition.signature_ids)

    def test_nobody_finds_out_who_has_signed(self):
        self._sign("jane@example.com")
        texts = [
            self._find(self._fill_in(email=email), 'o_myndaris_petition_message')[0].text_content().replace(email, "X")
            for email in ("jane@example.com", "john@example.com")]
        self.assertIn("X", texts[0])
        self.assertEqual(*texts)

    def test_closed_petition(self):
        pending = self._send_form("late@example.com")
        page = self._open(self._get_link(pending))
        form_page = self._open(self.petition.website_url)
        self.petition.state = 'closed'
        self._submit(form_page, '/sign', name="Jane Doe", email="jane@example.com", consent='1')
        self.assertEqual(self.petition.signature_ids, pending)
        self._submit(page, '/confirm')
        self.assertEqual(pending.state, 'pending')
        page = self._open(self.petition.website_url)
        self.assertFalse(self._find(page, 'o_myndaris_petition_form'))
        self.assertIn("This petition is closed", page.text_content())
        self.petition.state = 'victory'
        self.assertIn("Victory!", self._open(self.petition.website_url).text_content())

    def test_limits(self):
        self.website.myndaris_petition_hour_limit = 1
        self._fill_in()
        logger = 'odoo.addons.myndaris_petition.models.website'
        with self.assertLogs(logger, 'WARNING') as logs:
            for _number in range(2):
                page = self._fill_in(email="john@example.com")
                self.assertIn("try again in one hour", page.text_content())
        self.assertEqual(len(logs.output), 1, "One warning per hour")
        self.assertEqual(len(self.petition.signature_ids), 1)
        self.petition.signature_ids._confirm({})
        self._fill_in(email="john@example.com")
        self.assertEqual(len(self.petition.signature_ids), 2, "The confirmed ones do not use up the limit")
        self.website.myndaris_petition_hour_limit = 500
        main._recent_signatures.update({key: times * main.MAX_PER_VISITOR_HOUR for key, times in main._recent_signatures.items()})
        self.assertTrue(main._recent_signatures)
        self.assertIn("try again in one hour", self._fill_in(email="mary@example.com").text_content())

    def test_export(self):
        self._sign("jane@example.com", city="Valencia")
        self._sign("john@example.com", name="=1+1")
        self._send_form("pending@example.com")
        url = f'/petitions/{self.petition.id}/signatures.csv'
        self.assertNotIn("Jane", self.url_open(url).text)
        new_test_user(self.env, login='petition_designer', groups='base.group_user,website.group_website_designer')
        self.authenticate('petition_designer', 'petition_designer')
        self._open(url, status=404)
        self.authenticate('admin', 'admin')
        response = self.url_open(url)
        rows = list(csv.reader(io.StringIO(response.content.decode('utf-8-sig'))))
        self.assertEqual([row[:3] for row in rows], [["No.", "Name", "City"], ["1", "Jane Doe Smith", "Valencia"], ["2", "'=1+1", ""]])
        self.assertNotIn("example.com", response.text)

    def test_news(self):
        self.env['myndaris.petition.news'].create([
            {'petition_id': self.petition.id, 'name': "We have met the mayor", 'body': "<p>Good news</p>"},
            {'petition_id': self.petition.id, 'name': "Not yet", 'is_published': False},
        ])
        text = self._open(self.petition.website_url).text_content()
        self.assertIn("We have met the mayor", text)
        self.assertNotIn("Not yet", text)

    def test_credit_and_privacy_link(self):
        urls = ('/petitions', self.petition.website_url)
        for url in urls:
            page = self._open(url)
            self.assertNotIn("Myndaris", page.text_content())
            self.assertFalse(page.xpath('//a[@href="/privacy-page"]'))
        self.website.write({'myndaris_petition_credit': True, 'myndaris_petition_privacy_url': '/privacy-page'})
        for url in urls:
            link, = self._open(url).xpath('//a[@href="https://myndaris.com/"]')
            self.assertEqual((link.text, link.get('rel')), ("Powered by Myndaris", 'nofollow noopener'))
        self.assertTrue(self._open(self.petition.website_url).xpath('//a[@href="/privacy-page"]'))

    def test_menu_and_sitemap(self):
        self.assertTrue(self._open('/').xpath('//header//a[@href="/petitions"]'))
        self.env['ir.attachment'].search([('url', '=like', '/sitemap%')]).unlink()
        sitemap = self.url_open('/sitemap.xml').text
        self.assertIn('/petitions</loc>', sitemap)
        self.assertIn(self.petition.website_url, sitemap)
        self.assertNotIn(self.draft.website_url, sitemap)
