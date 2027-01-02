from odoo.tests import BaseCase, tagged

from odoo.addons.myndaris_business_card.models.business_card_link import clean_url
from odoo.addons.myndaris_business_card.tools import vcard
from odoo.addons.myndaris_business_card.tools.colors import get_contrast, get_ink, get_readable
from odoo.addons.myndaris_business_card.tools.names import split_name
from odoo.addons.myndaris_business_card.tools.phones import get_dial_number
from odoo.addons.myndaris_business_card.tools.urls import is_public_url


@tagged('-at_install', 'post_install')
class TestTools(BaseCase):

    def test_split_name(self):
        for name, expected in (
            ("Ana", ("Ana", "")),
            ("Ana García", ("Ana", "García")),
            ("Ana García López", ("Ana", "García López")),
            ("Ana María García López", ("Ana María", "García López")),
            ("Juan de la Cruz", ("Juan", "de la Cruz")),
            ("María del Carmen López Ruiz", ("María del Carmen", "López Ruiz")),
            ("Vincent van Gogh", ("Vincent", "van Gogh")),
            ("García López, Ana", ("Ana", "García López")),
            ("", ("", "")),
            (False, ("", "")),
        ):
            with self.subTest(name=name):
                self.assertEqual(split_name(name), expected)

    def test_vcard_escape_and_fold(self):
        self.assertEqual(vcard.escape("A, B; C\\D\r\nE"), "A\\, B\\; C\\\\D\\nE")
        content = vcard.build([('NOTE', "ñ" * 200), ('TITLE', False)])
        self.assertNotIn(b'TITLE', content)
        lines = content.split(b'\r\n')
        self.assertTrue(all(len(line) <= 75 for line in lines))
        for line in lines:
            # No letter has been cut in two.
            line.decode()
        self.assertIn("NOTE:" + "ñ" * 200, content.decode().replace('\r\n ', ''))

    def test_colors_are_readable(self):
        for color in ('#FFFFFF', '#000000', '#FFE600', '#1F4E79', '#808080', '#00FF00', '#FF0000'):
            with self.subTest(color=color):
                self.assertGreaterEqual(get_contrast(get_ink(color), color), 4.5)
                self.assertGreaterEqual(get_contrast(get_readable(color, '#FFFFFF'), '#FFFFFF'), 4.5)
                self.assertGreaterEqual(get_contrast(get_readable(color, '#101820'), '#101820'), 4.5)

    def test_dial_number(self):
        for number, expected in (
            ("+34 600 000 000", '+34600000000'),
            ("0034 600-000-000", '+34600000000'),
            ("600 000 000", '600000000'),
            ("112", '112'),
            ("+44 (0)20 7946 0958", '+442079460958'),
            ("+39 (0)6 1234567", '+39061234567'),
            ("(+34) 600 000 000", '+34600000000'),
            ("(0034) 600 000 000", '+34600000000'),
            ("(555) 123-4567", '5551234567'),
            ("555 123 - 4567", '5551234567'),
            ("030 / 1234567", '0301234567'),
            ("+49 33271 / 123456", '+4933271123456'),
            ("+1 (555) 123-4567 x12", '+15551234567,12'),
            ("+34 960 000 000 ext. 12", '+34960000000,12'),
            ("960 000 000, extensión 12", '960000000,12'),
            ("961234567 / 600123456", False),
            ("600 000 000 - 600 000 001", False),
            ("600 000 - 600 001", False),
            ("+34 600 000 000 / 601", False),
            ("961234567 / 68", False),
            ("+34 600 000 000 000 000", False),
            ("call me", False),
            ("(((", False),
            ("x12", False),
            ("", False),
            (False, False),
        ):
            with self.subTest(number=number):
                self.assertEqual(get_dial_number(number), expected)

    def test_public_url(self):
        for url, expected in (
            ("https://www.example.com/card/ana", True),
            ("http://www.example.com/card/ana", False),
            ("http://localhost:8069/card/ana", False),
            ("https://localhost/card/ana", False),
            ("https://192.168.1.20/card/ana", False),
            ("https://odoo.local/card/ana", False),
            ("https://intranet/card/ana", False),
        ):
            with self.subTest(url=url):
                self.assertEqual(is_public_url(url), expected)

    def test_clean_url(self):
        for value, expected in (
            ("www.example.com", "https://www.example.com"),
            ("Https://example.com/a?b=1#c", "https://example.com/a?b=1#c"),
            ("http://example.com", "http://example.com"),
            ("javascript:alert(1)", False),
            ("data:text/html,x", False),
            ("//example.com", False),
            ("/shop", False),
            ("https://", False),
            ('https://example.com/"onclick="x', False),
            ("two words.com", False),
            (False, False),
        ):
            with self.subTest(value=value):
                self.assertEqual(clean_url(value), expected)
