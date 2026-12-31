from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestStoreLocatorSettings(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env.ref('website.default_website')

    def test_default_map(self):
        values = self.website._get_myndaris_stores_map()
        self.assertEqual(values['mode'], 'ask')
        self.assertEqual(values['host'], 'tile.openstreetmap.org')
        self.assertEqual(values['credits'], [
            ["© OpenStreetMap contributors", 'https://www.openstreetmap.org/copyright'],
        ])
        self.assertIn('osmfoundation.org', values['privacy_url'])
        self.assertFalse(self.website.myndaris_stores_credit)

    def test_other_map_service(self):
        self.website.write({
            'myndaris_stores_tile_url': 'https://{s}.tile.example.com/{z}/{x}/{y}{r}.png?key=abc',
            'myndaris_stores_tile_credit': "© Example Maps",
            'myndaris_stores_tile_credit_url': 'https://www.example.com',
        })
        values = self.website._get_myndaris_stores_map()
        self.assertEqual(values['host'], 'tile.example.com')
        self.assertEqual([text for text, _url in values['credits']], [
            "© Example Maps", "© OpenStreetMap contributors"])
        self.assertFalse(values['privacy_url'])

    def test_own_server_needs_no_question(self):
        self.website.myndaris_stores_tile_url = '/tiles/{z}/{x}/{y}.png'
        values = self.website._get_myndaris_stores_map()
        self.assertEqual((values['mode'], values['host']), ('auto', ''))
        self.website.myndaris_stores_map = 'off'
        self.assertEqual(self.website._get_myndaris_stores_map()['mode'], 'off')

    def test_wrong_addresses(self):
        for url in (
            'http://tile.example.com/{z}/{x}/{y}.png',
            '//tile.example.com/{z}/{x}/{y}.png',
            'https://tile.example.com/{z}/{x}.png',
            'https://tile.example.com/{z}/{x}/{y}/{apikey}.png',
            'https://tile.example.com/{z}/{x}/{y}.png" onload="',
            'https://[abc].tile.example.com/{z}/{x}/{y}.png',
            'https://[tile.example.com/{z}/{x}/{y}.png',
            'https:///{z}/{x}/{y}.png',
        ):
            with self.subTest(url=url), self.assertRaises(ValidationError):
                self.website.myndaris_stores_tile_url = url
        with self.assertRaises(ValidationError):
            self.website.myndaris_stores_tile_privacy_url = 'javascript:alert(1)'

    def test_map_of_the_form(self):
        settings = self.env['myndaris.store'].get_map_settings(self.website.id)
        self.assertEqual(settings['tile_url'], 'https://tile.openstreetmap.org/{z}/{x}/{y}.png')
        self.assertEqual(settings, self.env['myndaris.store'].get_map_settings())
