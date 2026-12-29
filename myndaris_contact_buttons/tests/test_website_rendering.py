from datetime import timedelta

from lxml import html

from odoo import fields
from odoo.tests import HttpCase, tagged


@tagged('-at_install', 'post_install')
class TestContactButtonsRendering(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['myndaris.contact.button'].search([]).unlink()
        cls.websites = cls.env['website'].search([])
        cls.websites.write({
            'contact_buttons_enabled': True,
            'contact_buttons_calendar_id': False,
            'contact_buttons_position': 'left',
        })
        cls.button = cls.env['myndaris.contact.button'].create({
            'phone': "+34600000000",
            'name': "Write <b>us</b>",
            'message': "{page} {url}",
        })

    def _get_nav(self, url):
        response = self.url_open(url)
        self.assertEqual(response.status_code, 200)
        return html.fromstring(response.content).xpath("//nav[contains(@class, 'o_myndaris_contact_buttons')]")

    def test_visitor_sees_the_button(self):
        nav, = self._get_nav('/contactus?access_token=secret')
        self.assertIn('o_myndaris_contact_buttons_left', nav.get('class'))
        self.assertNotIn('d-none', nav.get('class').split())
        self.assertIn('o_not_editable', nav.get('class').split())
        self.assertEqual(
            nav.getparent().get('id'), 'wrapwrap',
            "Outside #wrapwrap, the buttons would cover the cookies bar, the dialogs and the mobile menu")
        self.assertIsNone(nav.get('data-open-intervals'))
        link, = nav.xpath(".//a")
        self.assertTrue(link.get('href').startswith('https://wa.me/34600000000?text='))
        self.assertIn('contactus', link.get('href'))
        self.assertNotIn('secret', link.get('href'), "The query string must not reach the message")
        self.assertEqual(link.get('rel'), 'noopener noreferrer')
        self.assertEqual(link.text_content().strip(), "Write <b>us</b>", "The label must be escaped")

    def test_title_written_as_content(self):
        """ The content of a t-set is HTML, but the message is plain text. """
        self.env['website.page'].create({
            'name': "Title test",
            'type': 'qweb',
            'key': 'myndaris_contact_buttons.title_test',
            'url': '/contact-buttons-title-test',
            'is_published': True,
            'arch': """<t t-name="myndaris_contact_buttons.title_test">
                <t t-call="website.layout">
                    <t t-set="additional_title">R&amp;D</t>
                    <div id="wrap"/>
                </t>
            </t>""",
        })
        nav, = self._get_nav('/contact-buttons-title-test')
        self.assertIn('?text=R%26D%20', nav.xpath(".//a")[0].get('href'))

    def test_hidden_when_closed(self):
        calendar = self.env['resource.calendar'].create({'name': "Closed"})
        calendar.attendance_ids.unlink()
        self.websites.contact_buttons_calendar_id = calendar
        nav, = self._get_nav('/')
        self.assertIn('d-none', nav.get('class').split())
        self.assertEqual(nav.get('data-open-intervals'), '[]')

    def test_cached_pages_follow_the_changes(self):
        """ Odoo keeps the pages of the visitors for one hour. """
        nav, = self._get_nav('/')
        self.button.name = "Sales"
        nav, = self._get_nav('/')
        self.assertEqual(nav.text_content().strip(), "Sales")
        self.button.unlink()
        self.assertFalse(self._get_nav('/'))

    def test_cached_pages_follow_the_schedule(self):
        calendar = self.env['resource.calendar'].create({
            'name': "Always open",
            'tz': 'UTC',
            'attendance_ids': [(5, 0, 0)] + [(0, 0, {
                'name': "Day %s" % day,
                'dayofweek': str(day),
                'hour_from': 0,
                'hour_to': 24,
                'day_period': 'full_day',
            }) for day in range(7)],
        })
        self.websites.contact_buttons_calendar_id = calendar
        nav, = self._get_nav('/')
        self.assertNotIn('d-none', nav.get('class').split())
        now = fields.Datetime.now()
        day_off = self.env['resource.calendar.leaves'].create({
            'name': "Closed for holidays",
            'calendar_id': calendar.id,
            'date_from': now - timedelta(days=1),
            'date_to': now + timedelta(days=1),
        })
        nav, = self._get_nav('/')
        self.assertIn('d-none', nav.get('class').split())
        day_off.unlink()
        nav, = self._get_nav('/')
        self.assertNotIn('d-none', nav.get('class').split())
        # Without the form of the schedule.
        calendar.attendance_ids.unlink()
        nav, = self._get_nav('/')
        self.assertIn('d-none', nav.get('class').split())
        calendar.unlink()
        nav, = self._get_nav('/')
        self.assertNotIn('d-none', nav.get('class').split())
        self.assertIsNone(nav.get('data-open-intervals'))

    def test_nothing_without_buttons(self):
        self.button.active = False
        self.assertFalse(self._get_nav('/'))
