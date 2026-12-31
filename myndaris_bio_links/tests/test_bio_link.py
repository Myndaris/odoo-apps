from datetime import datetime, timedelta

from freezegun import freeze_time

from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged('-at_install', 'post_install')
class TestBioLink(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.page = cls.env['myndaris.bio.page'].create({'name': "Olive", 'button_ids': [], 'social_ids': []})
        cls.Link = cls.env['myndaris.bio.link'].with_context(lang='en_US')

    def _create_button(self, **vals):
        return self.Link.create({'page_id': self.page.id, 'name': "Button", 'url': '/shop', **vals})

    def _create_social(self, **vals):
        return self.Link.create({'page_id': self.page.id, 'kind': 'social', **vals})

    def test_links_of_buttons(self):
        for url, href in (
            ('https://www.example.com/menu?table=2#wine', 'https://www.example.com/menu?table=2#wine'),
            (' www.example.com/menu ', 'https://www.example.com/menu'),
            ('example.com', 'https://example.com'),
            ('/shop', '/shop'),
            ('Hello@example.com', 'mailto:hello@example.com'),
            ('mailto:hello@example.com?subject=Table for two', 'mailto:hello@example.com?subject=Table%20for%20two'),
            ('+34 600 000 000', 'tel:+34600000000'),
            ('(910) 000-000', 'tel:910000000'),
            ('+44 (0)20 7946 0958', 'tel:+442079460958'),
            ('tel:+34600000000', 'tel:+34600000000'),
            ('112', 'tel:112'),
            ('tel:010', 'tel:010'),
            ('Https://www.example.com/Menu', 'https://www.example.com/Menu'),
        ):
            with self.subTest(url=url):
                self.assertEqual(self._create_button(url=url).href, href)

    def test_unsafe_or_wrong_links(self):
        for url in (
            False, 'javascript:alert(1)', 'JavaScript:alert(1)', 'java\nscript:alert(1)', 'data:text/html,hi',
            '//example.com', '/\\example.com', 'https://', 'https://exa mple.com', 'our shop', 'ftp://example.com',
            'vbscript:x', 'https://example.com/' + 'a' * 2000,
        ):
            with self.subTest(url=url), self.assertRaises(ValidationError):
                self._create_button(url=url)

    def test_social_profiles(self):
        for network, url, href in (
            ('instagram', '@olive.thyme', 'https://www.instagram.com/olive.thyme'),
            ('tiktok', 'olive', 'https://www.tiktok.com/@olive'),
            ('youtube', '@olive', 'https://www.youtube.com/@olive'),
            ('whatsapp', '+34 600 000 000', 'https://wa.me/34600000000'),
            ('whatsapp', '0034 600 000 000', 'https://wa.me/34600000000'),
            ('facebook', 'www.facebook.com/olive', 'https://www.facebook.com/olive'),
            ('linkedin', 'https://www.linkedin.com/in/jane-doe', 'https://www.linkedin.com/in/jane-doe'),
            ('website', 'www.example.com', 'https://www.example.com'),
        ):
            with self.subTest(network=network, url=url):
                self.assertEqual(self._create_social(network=network, url=url).href, href)
        for network, url in (
            ('whatsapp', '600 000 000'), ('whatsapp', '112'), ('spotify', '@olive'),
            # The address of a person and the one of a company are different.
            ('linkedin', '@jane-doe'), ('linkedin', 'jane.doe'),
            (False, 'https://www.example.com'),
        ):
            with self.subTest(network=network, url=url), self.assertRaises(ValidationError):
                self._create_social(network=network, url=url)

    def test_network_is_recognized(self):
        for url, network in (
            ('https://www.instagram.com/olive', 'instagram'),
            ('https://m.youtube.com/@olive', 'youtube'),
            ('twitter.com/olive', 'x'),
            ('Https://www.instagram.com/olive', 'instagram'),
            ('hello@example.com', 'email'),
            ('+34 600 000 000', 'phone'),
        ):
            with self.subTest(url=url):
                self.assertEqual(self._create_social(url=url).network, network)
        self.assertEqual(self._create_social(url='https://www.instagram.com/olive').display_name, "Instagram")
        with self.assertRaises(ValidationError):
            self._create_social(url='https://notinstagram.com/olive')

    def test_number_does_not_change_the_network(self):
        for network, url, new_url, href in (
            ('whatsapp', '+34 600 000 000', '+34 600 000 001', 'https://wa.me/34600000001'),
            ('tiktok', '@olive', '12345678', 'https://www.tiktok.com/@12345678'),
        ):
            with self.subTest(network=network):
                link = self._create_social(network=network, url=url)
                link.url = new_url
                self.assertEqual((link.network, link.href), (network, href))
        link = self._create_social(network='whatsapp', url='+34 600 000 000')
        with self.assertRaises(ValidationError):
            link.url = '600 000 001'

    def test_other_link_changes_the_network(self):
        link = self._create_social(network='whatsapp', url='+34 600 000 000')
        for url, network, href in (
            ('tel:+34600000000', 'phone', 'tel:+34600000000'),
            ('hello@example.com', 'email', 'mailto:hello@example.com'),
            ('+34 600 000 000', 'phone', 'tel:+34600000000'),
        ):
            with self.subTest(url=url):
                link.url = url
                self.assertEqual((link.network, link.href), (network, href))

    def test_icon_is_suggested(self):
        button = self._create_button(url='https://wa.me/34600000000')
        self.assertEqual(button.icon, 'whatsapp')
        button.url = 'hello@example.com'
        self.assertEqual(button.icon, 'email')
        button.url = '/newsletter'
        self.assertEqual(button.icon, 'email', "This link does not suggest any icon")
        button.icon = 'heart'
        button.url = 'https://wa.me/34600000000'
        self.assertEqual(button.icon, 'heart', "The icon chosen by the user is kept")

    def test_text_is_required(self):
        with self.assertRaises(ValidationError):
            self._create_button(name=" ")
        with self.assertRaises(ValidationError):
            self._create_button(name=False, kind='heading', url=False)
        self.assertFalse(self._create_button(name="Visit us", kind='heading', url=False).href)

    @freeze_time('2026-03-04 10:00:00')
    def test_dates(self):
        now = datetime(2026, 3, 4, 10)
        hour = timedelta(hours=1)
        for start, end, is_live in (
            (False, False, True),
            (now - hour, now + hour, True),
            (now, False, True),
            (now + hour, False, False),
            (False, now, False),
        ):
            with self.subTest(start=start, end=end):
                self.assertEqual(self._create_button(date_start=start, date_end=end).is_live, is_live)
        self.assertFalse(self._create_button(is_visible=False).is_live)
        with self.assertRaises(ValidationError):
            self._create_button(date_start=now, date_end=now - hour)
