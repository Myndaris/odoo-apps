import json
from datetime import datetime

from freezegun import freeze_time

from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged('-at_install', 'post_install')
class TestContactButton(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Button = cls.env['myndaris.contact.button'].with_context(lang='en_US')
        cls.Button.search([]).unlink()
        cls.website = cls.env.ref('website.default_website').with_context(lang='en_US')
        cls.website.write({
            'contact_buttons_enabled': True,
            'contact_buttons_calendar_id': False,
        })

    @classmethod
    def _create_calendar(cls):
        """ Wednesdays from 9:00 to 14:00 in Madrid (UTC+1 in winter). """
        return cls.env['resource.calendar'].create({
            'name': "Shop hours",
            'tz': 'Europe/Madrid',
            'company_id': cls.website.company_id.id,
            'attendance_ids': [(5, 0, 0), (0, 0, {
                'name': "Wednesday",
                'dayofweek': '2',
                'hour_from': 9,
                'hour_to': 14,
                'day_period': 'morning',
            })],
        })

    def test_whatsapp_link(self):
        button = self.Button.create({
            'button_type': 'whatsapp',
            'phone': "+34 600 000 000",
            'message': "Hi, {page} & more?\n{url}",
        })
        self.assertEqual(
            button._get_href("Red chair", "https://example.com/shop/red-chair"),
            "https://wa.me/34600000000?text=Hi%2C%20Red%20chair%20%26%20more%3F%0A"
            "https%3A%2F%2Fexample.com%2Fshop%2Fred-chair")
        button.phone = "0034 600-000-000"
        button.with_message = False
        self.assertEqual(button._get_href("Red chair", "https://example.com"), "https://wa.me/34600000000")

    def test_default_message(self):
        button = self.Button.create({'phone': "+34600000000"})
        self.assertEqual(
            button._get_message("Red chair", "https://example.com/a"),
            "Hello, I am writing about Red chair: https://example.com/a")

    def test_markers_are_replaced_once(self):
        button = self.Button.create({'phone': "+34600000000", 'message': "{page} {other} {url}"})
        self.assertEqual(button._get_message("{url}", "URL"), "{url} {other} URL")

    def test_phone_and_email_links(self):
        phone = self.Button.create({'button_type': 'phone', 'phone': "+34 (910) 00.00.00"})
        self.assertEqual(phone._get_href("Page", "https://example.com"), "tel:+34910000000")
        phone.phone = "900 000 000"
        self.assertEqual(phone._get_href("Page", "https://example.com"), "tel:900000000")
        email = self.Button.create({
            'button_type': 'email', 'email': "hello@example.com", 'message': "About {page}",
        })
        self.assertEqual(
            email._get_href("Red chair", "https://example.com"),
            "mailto:hello@example.com?subject=Red%20chair&body=About%20Red%20chair")

    def test_optional_zero_in_brackets(self):
        for phone, digits in (
            ("+44 (0)20 7946 0958", '442079460958'),
            ("0044 ( 0 ) 20 7946 0958", '442079460958'),
            # The zero is part of the number in Italy.
            ("+39 (0)6 0000 0000", '390600000000'),
        ):
            with self.subTest(phone=phone):
                button = self.Button.create({'phone': phone, 'with_message': False})
                self.assertEqual(button._get_href("Page", "https://example.com"), "https://wa.me/%s" % digits)
        button = self.Button.create({'button_type': 'phone', 'phone': "+44 (0)20 7946 0958"})
        self.assertEqual(button._get_href("Page", "https://example.com"), "tel:+442079460958")
        button.phone = "(0)20 7946 0958"
        self.assertEqual(button._get_href("Page", "https://example.com"), "tel:02079460958")

    def test_invalid_values(self):
        for vals in (
            {'button_type': 'whatsapp'},
            {'button_type': 'whatsapp', 'phone': "600 000 000"},
            {'button_type': 'whatsapp', 'phone': "+34 abc"},
            {'button_type': 'whatsapp', 'phone': "+34 910 000 000 / 01"},
            {'button_type': 'phone', 'phone': "910 000 000 / 01"},
            {'button_type': 'phone', 'phone': "javascript:alert(1)"},
            {'button_type': 'email', 'email': "hello"},
            {'button_type': 'phone', 'phone': "900000000", 'icon_color': "red;}"},
        ):
            with self.subTest(vals=vals), self.assertRaises(ValidationError):
                self.Button.create(vals)

    def test_label_and_color_by_type(self):
        button = self.Button.create({'button_type': 'phone', 'phone': "900000000"})
        self.assertEqual(button.display_name, "Call us")
        self.assertEqual(button.background_color, '#1A5FB4')
        button.write({'name': "Sales", 'background_color': '#112233'})
        self.assertEqual(button.display_name, "Sales")
        self.assertIn('#112233', button._get_render_values("Page", "https://example.com")['style'])

    def test_order_and_website(self):
        other_website = self.env['website'].create({'name': "Other"})
        self.Button.create([
            {'button_type': 'phone', 'phone': "900000000", 'sequence': 2},
            {'button_type': 'whatsapp', 'phone': "+34600000000", 'sequence': 1},
            {'button_type': 'email', 'email': "a@example.com", 'website_id': other_website.id},
            {'button_type': 'email', 'email': "b@example.com", 'active': False},
        ])
        values = self.website._get_contact_buttons_values()
        self.assertEqual([item['type'] for item in values['buttons']], ['whatsapp', 'phone'])
        self.assertIsNone(values['intervals'])
        self.assertFalse(values['hidden'])
        self.website.contact_buttons_enabled = False
        self.assertFalse(self.website._get_contact_buttons_values())

    def test_opening_hours(self):
        self.website.contact_buttons_calendar_id = self._create_calendar()
        self.Button.create([
            {'phone': "+34600000000"},
            {'button_type': 'email', 'email': "a@example.com", 'follow_schedule': False},
        ])
        # 4 March 2026 is a Wednesday: 10:00 UTC is 11:00 in Madrid.
        with freeze_time("2026-03-04 10:00:00"):
            values = self.website._get_contact_buttons_values()
        self.assertEqual([item['hidden'] for item in values['buttons']], [False, False])
        closing = datetime.fromisoformat("2026-03-04T13:00:00+00:00").timestamp()
        self.assertEqual(json.loads(values['intervals'])[0][1], closing)
        with freeze_time("2026-03-04 13:30:00"):
            values = self.website._get_contact_buttons_values()
        self.assertEqual([item['hidden'] for item in values['buttons']], [True, False])
        self.assertFalse(values['hidden'])

    def test_day_off(self):
        calendar = self._create_calendar()
        self.website.contact_buttons_calendar_id = calendar
        self.Button.create({'phone': "+34600000000"})
        self.env['resource.calendar.leaves'].create({
            'name': "Local holiday",
            'calendar_id': calendar.id,
            'date_from': "2026-03-03 23:00:00",
            'date_to': "2026-03-04 22:59:59",
        })
        with freeze_time("2026-03-04 10:00:00"):
            values = self.website._get_contact_buttons_values()
        self.assertTrue(values['hidden'])

    def test_deleted_schedule(self):
        calendar = self._create_calendar()
        self.website.contact_buttons_calendar_id = calendar
        self.Button.create({'phone': "+34600000000"})
        self.assertIsNotNone(self.website._get_contact_buttons_values()['intervals'])
        calendar.unlink()
        self.assertFalse(self.website.contact_buttons_calendar_id)
        self.assertIsNone(self.website._get_contact_buttons_values()['intervals'])

    def test_schedule_without_times(self):
        """ Odoo would place the hours of these schedules around noon: nobody has chosen them. """
        self.Button.create({'phone': "+34600000000"})
        for vals in ({'schedule_type': 'flexible'}, {'duration_based': True}):
            with self.subTest(vals=vals):
                calendar = self._create_calendar()
                self.website.contact_buttons_calendar_id = calendar
                # The schedule changes after being chosen.
                calendar.write(vals)
                values = self.website._get_contact_buttons_values()
                self.assertIsNone(values['intervals'])
                self.assertFalse(values['hidden'])
                self.website.contact_buttons_calendar_id = False
                with self.assertRaises(ValidationError):
                    self.website.contact_buttons_calendar_id = calendar

    def test_offset_limits(self):
        with self.assertRaises(ValidationError):
            self.website.contact_buttons_offset = -1
