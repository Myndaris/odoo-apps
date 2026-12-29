from datetime import timedelta

from lxml import html

from odoo import fields
from odoo.addons.website.tools import MockRequest
from odoo.tests import HttpCase, tagged

from .common import BusinessHoursMixin


@tagged('-at_install', 'post_install')
class TestBusinessHoursRendering(BusinessHoursMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['resource.calendar.leaves'].search([('resource_id', '=', False)]).unlink()
        cls.websites = cls.env['website'].search([])
        cls.calendar = cls._create_calendar(
            cls.env.ref('website.default_website').company_id, hours=[(0, 24)], weekdays=range(7))
        cls.websites.write({
            'business_hours_calendar_id': cls.calendar.id,
            'business_hours_notice_enabled': True,
            'business_hours_notice_days': 7,
        })

    def _get_content(self):
        result = self.make_jsonrpc_request('/myndaris_business_hours/hours')
        return result, html.fromstring('<div>%s</div>' % result['html'])

    def _get_notices(self):
        response = self.url_open('/')
        self.assertEqual(response.status_code, 200)
        return html.fromstring(response.content).xpath("//div[contains(@class, 'o_myndaris_closing_notices')]")

    def test_visitor_sees_the_hours(self):
        result, content = self._get_content()
        self.assertTrue(0 < result['refresh'] <= 25 * 3600)
        self.assertTrue(content.xpath("//p[contains(@class, 'o_myndaris_hours_open')]"))
        self.assertEqual(len(content.xpath("//table//tr")), 7)
        self.assertEqual(len(content.xpath("//tr[@aria-current='date']")), 1)
        self.assertFalse(content.xpath("//*[contains(@class, 'o_myndaris_hours_closings')]"))
        self.assertFalse(self._get_notices())

    def test_closing_now(self):
        now = fields.Datetime.now()
        self._create_closing(
            self.calendar, now - timedelta(days=2), now + timedelta(days=2), text="Works <b>here</b>")
        _result, content = self._get_content()
        self.assertTrue(content.xpath("//p[contains(@class, 'o_myndaris_hours_closed')]"))
        self.assertIn("Works <b>here</b>", content.text_content(), "The text must be escaped")
        self.assertNotIn("Private reason", content.text_content())
        notices, = self._get_notices()
        self.assertNotIn('d-none', notices.get('class').split())
        self.assertIn("Works <b>here</b>", notices.text_content())
        self.assertNotIn("Private reason", notices.text_content())

    def test_not_configured(self):
        self.calendar.attendance_ids.unlink()
        result, content = self._get_content()
        self.assertFalse(result['refresh'])
        self.assertFalse(content.text_content().strip(), "Visitors must not see the message for the editors")
        self.authenticate('admin', 'admin')
        _result, content = self._get_content()
        self.assertTrue(content.xpath("//p[contains(@class, 'alert')]"))

    def test_block_for_the_editor(self):
        """ The block is offered in the editor with a preview, and can be dropped next to a text. """
        with MockRequest(self.env, website=self.env.ref('website.default_website')):
            snippets = html.fromstring(str(self.env['ir.ui.view'].render_public_asset('website.snippets')))
        blocks = snippets.xpath("//section[@data-snippet='s_myndaris_business_hours']")
        self.assertEqual(len(blocks), 2)
        self.assertEqual(len(blocks[0].xpath(".//table//tr")), 7)
        addition, = snippets.xpath("//div[@id='so_content_addition']")
        self.assertIn('.s_myndaris_business_hours', addition.get('data-selector'))
        self.assertIn('.s_countdown', addition.get('data-selector'))
