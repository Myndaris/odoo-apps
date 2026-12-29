import base64
import io

from PIL import Image

from odoo.exceptions import ValidationError
from odoo.fields import Command
from odoo.tests import tagged

from odoo.addons.myndaris_legal_guarantee_notice.models import garan_label
from odoo.addons.myndaris_legal_guarantee_notice.tests.common import LegalGuaranteeCommon


@tagged('post_install', '-at_install')
class TestGaranLabel(LegalGuaranteeCommon):

    def _get_image(self, content):
        return Image.open(io.BytesIO(base64.b64decode(content)))

    def test_format_years(self):
        self.assertEqual(garan_label.format_years(5.0), '5')
        self.assertEqual(garan_label.format_years(2.5), '2,5')
        self.assertEqual(garan_label.format_years(10.0), '10')

    def test_label_is_drawn(self):
        label = self._get_image(self.garan_product.myndaris_garan_label)
        self.assertEqual(label.format, 'PNG')
        self.assertEqual(label.size, (1122, 1181))
        nested_label = self._get_image(self.garan_product.myndaris_garan_nested_label)
        self.assertEqual(nested_label.format, 'PNG')
        self.assertEqual(nested_label.size, (1106, 170))

    def test_label_follows_its_fields(self):
        product = self.garan_product.product_tmpl_id
        label = product.myndaris_garan_label
        nested_label = product.myndaris_garan_nested_label

        product.myndaris_garan_model = "WM-600"
        self.assertNotEqual(product.myndaris_garan_label, label)
        self.assertEqual(product.myndaris_garan_nested_label, nested_label)

        product.myndaris_garan_years = 2.5
        self.assertNotEqual(product.myndaris_garan_nested_label, nested_label)

        product.myndaris_garan_years = 0
        self.assertFalse(product.myndaris_garan_label)
        self.assertFalse(product.myndaris_garan_nested_label)
        self.assertFalse(product._myndaris_get_garan_values())

    def test_invalid_values(self):
        for values in (
            {'myndaris_garan_years': 2},  # it has to be longer than the legal guarantee
            {'myndaris_garan_years': -3},
            {'myndaris_garan_years': 3.2},
            {'myndaris_garan_years': 100},
            {'myndaris_garan_brand': False},
            {'myndaris_garan_model': "  "},
            {'myndaris_garan_model': "M" * 60},
            {'myndaris_garan_brand': "小米"},  # the font does not have these letters
            {'myndaris_garan_model': "WM-500 😀"},
        ):
            with self.subTest(values=values), self.assertRaises(ValidationError):
                self._create_product(**{**self.garan_values, **values})

    def test_missing_characters(self):
        for text in ("Müller & Søn™", "Łódź №5", "Αθήνα", "Завод Ґ", "WM-500/A (2,5 kg) ½"):
            with self.subTest(text=text):
                self.assertFalse(garan_label.get_missing_characters(text))
        self.assertEqual(garan_label.get_missing_characters("小米 X小Ａ"), ["小", "米", "Ａ"])

    def test_product_without_label(self):
        self.assertFalse(self.product.myndaris_garan_label)
        self.assertFalse(self.product.product_tmpl_id._myndaris_get_garan_values())

    def test_duplicate_has_no_label(self):
        """ The guarantee of the producer is only for that model. """
        duplicate = self.garan_product.product_tmpl_id.copy()
        self.assertFalse(duplicate.myndaris_garan_years)
        self.assertFalse(duplicate.myndaris_garan_brand)
        self.assertFalse(duplicate.myndaris_garan_label)

    def test_values(self):
        product = self.garan_product.product_tmpl_id
        values = product._myndaris_get_garan_values()
        self.assertEqual(values['name'], "Washing machine")
        self.assertIn('myndaris_garan_label', values['label_url'])
        self.assertIn('access_token=', values['label_url'])
        self.assertIn('myndaris_garan_nested_label', values['nested_label_url'])
        self.assertIn("5-year", values['summary'])
        for text in ("5 years", "Acme", "WM-500"):
            self.assertIn(text, values['description'])

        # The fields are hidden in the form if it is not goods: the label cannot be shown either.
        combo = self.env['product.combo'].create({
            'name': "Test combo",
            'combo_item_ids': [Command.create({'product_id': self.product.id})],
        })
        product.write({'type': 'combo', 'combo_ids': [Command.link(combo.id)]})
        self.assertFalse(product._myndaris_get_garan_values())
        product.type = 'service'
        self.assertFalse(product._myndaris_get_garan_values())
