import json

from lxml import html

from odoo import http
from odoo.addons.website.tools import MockRequest
from odoo.fields import Command
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tools import mute_logger

from ..controllers import main
from .common import CalculatorMixin


@tagged('post_install', '-at_install')
class TestCalculatorWebsite(CalculatorMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env['website'].search([], limit=1, order='sequence, id')
        cls.calculator = cls._create_calculator(is_published=True)

    def setUp(self):
        super().setUp()
        main._recent_requests.clear()

    def _get_block(self, calculator_id):
        content = self.make_jsonrpc_request('/myndaris_calculator/block', {'calculator_id': calculator_id})
        return content and html.fromstring(content)

    def _send(self, **values):
        if not getattr(self, 'session', None):
            self.authenticate(None, None)
        data = {
            'csrf_token': http.Request.csrf_token(self),
            'calculator_id': self.calculator.id,
            'answers': json.dumps({'area': '10', 'price': self._get_choice(self.calculator, "Vinyl")}),
            'name': "Ana Ruiz",
            'email': 'ana@example.com',
            'message': "Hello",
            'website': '',
            **values,
        }
        return self.url_open('/myndaris_calculator/send', data=data)

    def _get_requests(self):
        return self.env['myndaris.calculator.request'].search([('calculator_id', '=', self.calculator.id)])

    def test_page(self):
        response = self.url_open(self.calculator.website_url)
        self.assertEqual(response.status_code, 200)
        page = html.fromstring(response.content)
        self.assertEqual(page.xpath("//h1/text()"), ["Floor"])
        self.assertIn("Price of a <b>new</b> floor", page.xpath("//p[contains(@class, 'o_myndaris_calculator_text')]/text()"))
        self.assertIn("1,331.00", page.xpath("//*[@data-result='total']")[0].text_content())
        self.assertEqual(page.xpath("//meta[@name='description']/@content"), ["Price of a <b>new</b> floor"])
        level, = page.xpath("//div[@data-code='level']")
        self.assertEqual(level.get('hidden'), 'hidden')
        self.assertNotIn("Secret margin", response.text)
        for field in page.xpath("//div[contains(@class, 'o_myndaris_calculator_fields')]//*[@id]"):
            if field.tag in ('input', 'select'):
                self.assertTrue(page.xpath("//label[@for='%s']" % field.get('id')), "Every field needs its label")
        for field in page.xpath("//div[@data-code]"):
            error, = field.xpath("./div[contains(@class, 'o_myndaris_calculator_error')]")
            self.assertTrue(field.xpath(".//*[contains(@aria-describedby, '%s')]" % error.get('id')))

    def test_archived(self):
        """ An archived calculator is no longer on the website, although it was published. """
        self.calculator.active = False
        with mute_logger('odoo.http'):
            self.assertEqual(self.url_open(self.calculator.website_url).status_code, 404)
        self.assertFalse(self._get_block(self.calculator.id))
        self.assertIn('common', self._send().json()['errors'])

    def test_unpublished(self):
        self.calculator.is_published = False
        with mute_logger('odoo.http'):
            self.assertIn(self.url_open(self.calculator.website_url).status_code, (403, 404))
        self.assertFalse(self._get_block(self.calculator.id))
        self.assertEqual(self._send().json()['errors'].keys(), {'common'})
        self.authenticate('admin', 'admin')
        block = self._get_block(self.calculator.id)
        self.assertTrue(block.xpath("//*[contains(@class, 'alert-warning')]"))
        self.assertTrue(block.xpath("//*[@data-result='total']"))

    def test_block(self):
        block = self._get_block(self.calculator.id)
        self.assertTrue(block.xpath("//h2[text()='Floor']"))
        self.assertFalse(block.xpath("//*[contains(@class, 'alert')]"))
        self.assertFalse(self._get_block(0))
        self.assertFalse(self._get_block('1 or 1'))
        config = json.loads(block.xpath("//@data-config")[0])
        self.assertEqual(config['results'][1]['formula'][0], '+')
        self.assertEqual(config['fields'][3]['visible_if'], ['>', ['name', 'remove'], 0])

    def test_other_website(self):
        self.calculator.website_id = self.env['website'].create({'name': "Other"})
        with mute_logger('odoo.http'):
            self.assertEqual(self.url_open(self.calculator.website_url).status_code, 404)
        self.assertFalse(self._get_block(self.calculator.id))
        self.assertIn('common', self._send().json()['errors'])

    def test_sitemap(self):
        other_website = self.env['website'].create({'name': "Other"})
        calculators = [
            self._create_calculator(name="Other website", is_published=True, website_id=other_website.id),
            self._create_calculator(name="Unpublished"),
            self._create_calculator(name="Archived", is_published=True, active=False),
        ]
        website = self.website.with_user(self.website.user_id).with_context(website_id=self.website.id)
        urls = [page['loc'] for page in website._enumerate_pages(query_string='/calculator')]
        self.assertIn(self.calculator.website_url, urls)
        for calculator in calculators:
            self.assertNotIn(calculator.website_url, urls)

    def test_credit_is_off_by_default(self):
        self.assertFalse(self.website.myndaris_calculator_credit)
        self.assertNotIn("Powered by Myndaris", self.url_open(self.calculator.website_url).text)
        self.assertNotIn("myndaris.com", self.url_open(self.calculator.website_url).text)
        self.website.myndaris_calculator_credit = True
        links = html.fromstring(self.url_open(self.calculator.website_url).content).xpath("//a[@href='https://myndaris.com/']")
        self.assertEqual(len(links), 1)
        self.assertEqual((links[0].text, links[0].get('rel'), links[0].get('target')), ("Powered by Myndaris", 'nofollow noopener', '_blank'))

    def test_send(self):
        self.assertEqual(self._send(email=' Ana@Example.com ').json(), {'sent': True})
        request = self._get_requests()
        self.assertEqual((request.name, request.email, request.message), ("Ana Ruiz", 'ana@example.com', "Hello"))
        self.assertIn('275.00', request.result)
        self.assertEqual(request.website_id, self.website)
        self.assertFalse(request.message_follower_ids, "The visitor must not follow the internal messages")

    def test_send_wrong_data(self):
        errors = self._send(name=' ', email='no', answers=json.dumps({'area': '1'})).json()['errors']
        self.assertEqual(errors['contact'].keys(), {'name', 'email'})
        self.assertEqual(errors['fields'].keys(), {'area', 'price'})
        for answers in ('[]', '{', 'x' * 30000, '[' * 19000):
            self.assertTrue(self._send(answers=answers).json()['errors']['fields'])
        self.assertIn('common', self._send(calculator_id='0 or 1').json()['errors'])
        self.assertFalse(self._get_requests())

    def test_send_after_a_change(self):
        """ The visitor is told that the calculator has changed, even if the wrong field is not on the open page. """
        vinyl = self._get_choice(self.calculator, "Vinyl")
        answers = json.dumps({'area': '10', 'price': vinyl})
        self.calculator.field_ids.filtered(lambda field: field.code == 'price').choice_ids.filtered(
            lambda choice: str(choice.id) == vinyl).unlink()
        self.calculator.field_ids = [Command.create({'sequence': 9, 'label': "Rooms", 'code': 'rooms'})]
        errors = self._send(answers=answers).json()['errors']
        self.assertEqual(errors['fields'].keys(), {'price', 'rooms'})
        self.assertIn("reload the page", errors['common'])
        self.assertFalse(self._get_requests())

    def test_send_needs_the_form(self):
        with mute_logger('odoo.http'):
            self.assertEqual(self._send(csrf_token='wrong').status_code, 400)
        self.assertEqual(self._send(website='https://example.com').json(), {'sent': True})
        self.assertFalse(self._get_requests(), "The trap for programs must not save anything")
        self.calculator.contact_enabled = False
        self.assertIn('common', self._send().json()['errors'])

    def test_send_too_many(self):
        for _number in range(main.MAX_PER_VISITOR_HOUR):
            self.assertTrue(self._send().json().get('sent'))
        self.assertIn('common', self._send().json()['errors'])
        self.assertEqual(len(self._get_requests()), main.MAX_PER_VISITOR_HOUR)

    def test_portal_user_does_not_follow_the_request(self):
        new_test_user(self.env, 'calculator_portal', password='calculator_portal', groups='base.group_portal', email='portal@example.com')
        self.authenticate('calculator_portal', 'calculator_portal')
        self.assertTrue(self._send().json().get('sent'))
        self.assertFalse(self._get_requests().message_follower_ids)

    def test_block_in_the_editor(self):
        """ The block is offered in the editor, with a published calculator. """
        with MockRequest(self.env, website=self.website):
            snippets = html.fromstring(str(self.env['ir.ui.view'].render_public_asset('website.snippets')))
        blocks = snippets.xpath("//section[@data-snippet='s_myndaris_calculator']")
        self.assertEqual(len(blocks), 2)
        self.assertEqual(blocks[0].get('data-calculator-id'), str(self.calculator.id))
        self.assertTrue(blocks[0].xpath(".//*[@data-result='total']"))
        chooser, = snippets.xpath("//we-many2one[@data-model='myndaris.calculator']")
        self.assertEqual(json.loads(chooser.get('data-domain')), [['website_id', 'in', [False, self.website.id]]])
