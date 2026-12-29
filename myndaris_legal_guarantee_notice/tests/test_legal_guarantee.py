import base64

from lxml import html

from odoo.fields import Command
from odoo.tests import tagged
from odoo.tools import file_open

from odoo.addons.myndaris_legal_guarantee_notice.models.notice_texts import NOTICE_TEXTS
from odoo.addons.myndaris_legal_guarantee_notice.tests.common import LegalGuaranteeCommon


@tagged('post_install', '-at_install')
class TestLegalGuarantee(LegalGuaranteeCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.garan_order = cls.env['sale.order'].create({
            'partner_id': cls.partner.id,
            'website_id': cls.website.id,
            'order_line': [Command.create({'product_id': cls.garan_product.id})],
        })
        cls.confirmation_template = cls.garan_order._get_confirmation_template()

    # === Notice === #

    def test_official_files(self):
        self.assertEqual(len(NOTICE_TEXTS), 24)
        for lang in NOTICE_TEXTS:
            with self.subTest(lang=lang):
                notice = self.website._myndaris_get_notice(lang)
                self.assertEqual(notice['lang'], lang)
                with file_open(notice['image_url'].lstrip('/'), 'rb') as image:
                    content = image.read()
                if notice['image_url'].endswith('.png'):
                    self.assertTrue(content.startswith(b'\x89PNG'))
                else:
                    self.assertIn(b'<svg', content)
                    # Odoo does not let the pictures load anything, not even embedded bitmaps.
                    self.assertNotIn(b'<image', content)
                    self.assertNotIn(b'<style', content)
                with file_open(notice['pdf_path'], 'rb') as pdf:
                    self.assertEqual(pdf.read(5), b'%PDF-')
                self.assertTrue(
                    notice['information_url'].startswith('https://europa.eu/youreurope/'))

    def test_notice_lang(self):
        self.website.default_lang_id = self.env.ref('base.lang_en')
        for lang_code, expected in (
            ('es_ES', 'es'), ('es_MX', 'es'), ('fr_BE', 'fr'), ('bg_BG', 'bg'),
            ('ca_ES', 'es'),  # no official version: the one that its speakers can read
            ('zh_CN', 'en'),  # no official version: language of the website
            (False, 'en'),
        ):
            with self.subTest(lang_code=lang_code):
                self.assertEqual(self.website._myndaris_get_notice_lang(lang_code), expected)

    def test_fallback_lang(self):
        self.website.myndaris_guarantee_fallback_lang = 'pt'
        self.assertEqual(self.website._myndaris_get_notice_lang('zh_CN'), 'pt')
        self.assertEqual(self.website._myndaris_get_notice_lang('ca_ES'), 'es')
        self.assertEqual(self.website._myndaris_get_notice_lang('de_DE'), 'de')

    def test_notice_in_the_language_of_the_customer(self):
        website = self.website.with_context(lang='en_US')
        self.assertEqual(website._myndaris_get_notice()['lang'], 'en')
        self.assertEqual(website._myndaris_get_notice('unknown')['lang'], 'en')
        self.assertEqual(website._myndaris_get_notice('de')['lang'], 'de')

    # === Products === #

    def test_goods(self):
        self.assertTrue(self.product.product_tmpl_id._myndaris_is_goods())
        self.assertFalse(self.service_product.product_tmpl_id._myndaris_is_goods())

    def test_combo_goods(self):
        combo = self.env['product.combo'].create({
            'name': "Test combo",
            'combo_item_ids': [Command.create({'product_id': self.service_product.id})],
        })
        combo_product = self._create_product(
            name="Test combo product", type='combo', combo_ids=[Command.link(combo.id)],
        ).product_tmpl_id
        self.assertFalse(combo_product._myndaris_is_goods())
        combo.combo_item_ids = [Command.create({'product_id': self.garan_product.id})]
        self.assertTrue(combo_product._myndaris_is_goods())
        self.assertTrue(combo_product.with_user(self.public_user)._myndaris_is_goods())

    # === Before the order === #

    def _render_order_guarantees(self, order, show_garan_labels=True):
        content = self.env['ir.qweb']._render(
            'myndaris_legal_guarantee_notice.order_guarantees', {
                'website': self.website,
                'website_sale_order': order,
                'show_garan_labels': show_garan_labels,
            })
        root = html.fromstring(f'<div>{content}</div>')
        return (
            len(root.xpath("//a[@data-myndaris-guarantee-modal='o_myndaris_notice_modal']")),
            len(root.xpath("//a[@data-myndaris-guarantee-modal='o_myndaris_garan_modal']")),
        )

    def test_before_the_order(self):
        self.assertEqual(self._render_order_guarantees(self.garan_order), (1, 1))
        self.assertEqual(
            self._render_order_guarantees(self.garan_order, show_garan_labels=False), (1, 0))
        self.assertEqual(self._render_order_guarantees(self.cart), (1, 0))

        self.website.myndaris_guarantee_in_checkout = False
        # The label has to be there whenever the producer offers its guarantee.
        self.assertEqual(self._render_order_guarantees(self.garan_order), (0, 1))
        self.website.myndaris_guarantee_enabled = False
        self.assertEqual(self._render_order_guarantees(self.garan_order), (0, 0))

    def test_order_of_services(self):
        self.garan_order.order_line = [
            Command.clear(), Command.create({'product_id': self.service_product.id})]
        self.assertEqual(self._render_order_guarantees(self.garan_order), (0, 0))
        self.assertFalse(self.garan_order._myndaris_get_guarantee_attachments())

    def _render_navigation_buttons(self, step_href):
        content = self.env['ir.qweb']._render('website_sale.navigation_buttons', {
            'website': self.website,
            'website_sale_order': self.garan_order,
            'current_website_checkout_step_href': step_href,
            'next_website_checkout_step': self.env.ref('website_sale.checkout_step_payment'),
            'next_website_checkout_step_href': '/shop/payment',
            'hide_payment_button': True,
        })
        root = html.fromstring(f'<div>{content}</div>')
        return (
            len(root.xpath("//a[@data-myndaris-guarantee-modal='o_myndaris_notice_modal']")),
            len(root.xpath("//a[@data-myndaris-guarantee-modal='o_myndaris_garan_modal']")),
        )

    def test_checkout_steps(self):
        """ The notice and the labels are next to the button that places the order. """
        self.assertEqual(self._render_navigation_buttons('/shop/payment'), (1, 1))
        self.assertEqual(self._render_navigation_buttons('/shop/checkout'), (0, 0))

    # === Confirmation email === #

    def _get_email_attachments(self, order, template=None):
        result = order._process_attachments_for_template_post(
            template or self.confirmation_template)
        return result.get(order.id, {}).get('attachments', [])

    def test_email_attachments(self):
        self.partner.lang = 'en_US'
        notice_file, label_file = self._get_email_attachments(self.garan_order)
        self.assertEqual(notice_file[0], f"{NOTICE_TEXTS['en']['title']}.pdf")
        self.assertTrue(base64.b64decode(notice_file[1]).startswith(b'%PDF-'))
        self.assertEqual(label_file[0], "GARAN Acme WM-500.png")
        self.assertTrue(base64.b64decode(label_file[1]).startswith(b'\x89PNG'))

    def test_email_is_generated_with_attachments(self):
        values = self.confirmation_template._generate_template(
            self.garan_order.ids, ('attachment_ids',))
        names = [name for name, _content in values[self.garan_order.id]['attachments']]
        self.assertIn("GARAN Acme WM-500.png", names)

    def test_email_without_attachments(self):
        other_template = self.confirmation_template.copy()
        self.assertFalse(self._get_email_attachments(self.garan_order, other_template))

        backend_order = self.garan_order.copy({'website_id': False})
        self.assertFalse(self._get_email_attachments(backend_order))

        self.website.myndaris_guarantee_in_email = False
        self.assertFalse(self._get_email_attachments(self.garan_order))

    # === Settings === #

    def test_settings(self):
        settings = self.env['res.config.settings'].create({'website_id': self.website.id})
        self.assertTrue(settings.myndaris_guarantee_enabled)
        settings.write({
            'myndaris_guarantee_in_footer': False, 'myndaris_guarantee_fallback_lang': 'fr'})
        settings.execute()
        self.assertFalse(self.website.myndaris_guarantee_in_footer)
        self.assertEqual(self.website.myndaris_guarantee_fallback_lang, 'fr')
