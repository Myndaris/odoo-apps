from datetime import timedelta

from lxml import html

from odoo import fields
from odoo.addons.http_routing.tests.common import MockRequest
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
            cls.env.ref('base.default_website').company_id, hours=[(0, 24)], weekdays=range(7))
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
        """ The block is offered in the editor with a preview. """
        with MockRequest(self.env, website=self.env.ref('base.default_website')) as request:
            snippets = html.fromstring(str(request.env['ir.ui.view'].render_public_asset('website.snippets')))
        blocks = snippets.xpath("//section[@data-snippet='s_myndaris_business_hours']")
        self.assertEqual(len(blocks), 2)
        self.assertEqual(len(blocks[0].xpath(".//table//tr")), 7)

    def test_pages_follow_the_closing_dates(self):
        self.assertFalse(self._get_notices())
        now = fields.Datetime.now()
        closing = self._create_closing(self.calendar, now - timedelta(days=2), now + timedelta(days=2))
        notices, = self._get_notices()
        self.assertIn("Holidays", notices.text_content())
        closing.business_hours_text = "Works"
        notices, = self._get_notices()
        self.assertIn("Works", notices.text_content())
        closing.update_field_translations('business_hours_text', {'en_US': "Inventory"})
        notices, = self._get_notices()
        self.assertIn("Inventory", notices.text_content())
        closing.business_hours_notice = False
        self.assertFalse(self._get_notices())
        closing.business_hours_notice = True
        self.assertTrue(self._get_notices())
        self.websites.business_hours_notice_enabled = False
        self.assertFalse(self._get_notices())
        self.websites.business_hours_notice_enabled = True
        self.assertTrue(self._get_notices())
        closing.unlink()
        self.assertFalse(self._get_notices())

    def test_pages_follow_the_schedule(self):
        now = fields.Datetime.now()
        self._create_closing(self.calendar, now - timedelta(days=2), now + timedelta(days=2))
        notices, = self._get_notices()
        in_madrid = notices.text_content()
        self.websites.company_id.tz = 'Asia/Tokyo'
        notices, = self._get_notices()
        in_tokyo = notices.text_content()
        self.assertNotEqual(in_madrid, in_tokyo)
        # The notice has no times if the business does not open.
        self.calendar.attendance_ids.unlink()
        notices, = self._get_notices()
        self.assertNotEqual(in_tokyo, notices.text_content())

    def test_pages_follow_the_schedule_of_the_company(self):
        now = fields.Datetime.now()
        companies = self.websites.company_id
        self.websites.business_hours_calendar_id = False
        companies.resource_calendar_id = self._create_calendar(companies[0])
        self.assertFalse(self._get_notices())
        self._create_closing(self.calendar, now - timedelta(days=2), now + timedelta(days=2))
        self.assertFalse(self._get_notices())
        companies.resource_calendar_id = self.calendar
        self.assertTrue(self._get_notices())

    def test_deleted_schedule(self):
        """ The pages do not fail when the schedule of the website is deleted. """
        companies = self.websites.company_id
        companies.resource_calendar_id = self._create_calendar(companies[0])
        self.assertTrue(self._get_content()[1].xpath("//table"))
        self.calendar.unlink()
        self.assertFalse(self.websites.business_hours_calendar_id)
        self.assertTrue(self._get_content()[1].xpath("//table"))
        self.assertFalse(self._get_notices())
