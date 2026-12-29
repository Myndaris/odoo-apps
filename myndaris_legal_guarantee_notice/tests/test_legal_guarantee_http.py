import base64

from lxml import html

from odoo.fields import Command
from odoo.http import root
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.myndaris_legal_guarantee_notice.models.notice_texts import NOTICE_TEXTS
from odoo.addons.myndaris_legal_guarantee_notice.tests.common import LegalGuaranteeCommon

NOTICE_LINK = "//a[@data-myndaris-guarantee-modal='o_myndaris_notice_modal']"
GARAN_LINK = "//a[@data-myndaris-guarantee-modal='o_myndaris_garan_modal']"


@tagged('post_install', '-at_install')
class TestLegalGuaranteeHttp(HttpCase, LegalGuaranteeCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Only the links of each page
        cls.website.myndaris_guarantee_in_footer = False
        cls.product_url = cls.garan_product.product_tmpl_id.website_url

    def _get_page(self, url):
        response = self.url_open(url)
        self.assertEqual(response.status_code, 200)
        return html.fromstring(response.text)

    def test_product_page(self):
        page = self._get_page(self.product_url)
        self.assertEqual(len(page.xpath(NOTICE_LINK)), 1)
        self.assertEqual(len(page.xpath(GARAN_LINK)), 1)
        self.assertEqual(len(page.xpath("//div[@id='o_myndaris_notice_modal']")), 1)
        self.assertEqual(len(page.xpath("//div[@id='o_myndaris_garan_modal']")), 1)

        product = self.garan_product.product_tmpl_id
        for url, content in (
            (page.xpath(f"{GARAN_LINK}/@href")[0], product.myndaris_garan_label),
            (page.xpath(f"{GARAN_LINK}/img/@src")[0], product.myndaris_garan_nested_label),
        ):
            response = self.url_open(url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers['Content-Type'], 'image/png')
            self.assertEqual(response.content, base64.b64decode(content))

    def test_product_page_without_label(self):
        page = self._get_page(self.product.product_tmpl_id.website_url)
        self.assertEqual(len(page.xpath(NOTICE_LINK)), 1)
        self.assertFalse(page.xpath(GARAN_LINK))

    def test_product_page_of_a_service(self):
        page = self._get_page(self.service_product.product_tmpl_id.website_url)
        self.assertFalse(page.xpath(NOTICE_LINK))
        self.assertFalse(page.xpath(GARAN_LINK))

    def test_link_text(self):
        self.website.myndaris_guarantee_link_text = "3 years of legal guarantee"
        link = self._get_page(self.product_url).xpath(NOTICE_LINK)[0]
        self.assertEqual(link.text_content().strip(), "3 years of legal guarantee")

    def test_cart(self):
        order = self.env['sale.order'].create({
            'partner_id': self.public_partner.id,
            'website_id': self.website.id,
            'order_line': [Command.create({'product_id': self.garan_product.id})],
        })
        session = self.authenticate(None, None)
        session['sale_order_id'] = order.id
        root.session_store.save(session)

        page = self._get_page('/shop/cart')
        summary = "//div[@id='o_cart_summary']"
        self.assertEqual(len(page.xpath(f"{summary}{NOTICE_LINK}")), 1)
        self.assertFalse(page.xpath(f"{summary}{GARAN_LINK}"))
        # The express payment buttons place the order: the notice goes before them.
        self.assertEqual(len(page.xpath(
            f"{summary}{NOTICE_LINK}/following::form[@name='o_payment_express_checkout_form']")), 1)
        self.assertEqual(len(page.xpath(f"//div[@id='cart_products']{GARAN_LINK}")), 1)

    def test_footer(self):
        self.assertFalse(self._get_page('/').xpath(f"//footer{NOTICE_LINK}"))
        self.website.myndaris_guarantee_in_footer = True
        self.assertEqual(len(self._get_page('/').xpath(f"//footer{NOTICE_LINK}")), 1)

    def test_notice_page(self):
        page = self._get_page('/legal-guarantee')
        self.assertEqual(
            page.xpath("//div[@id='wrap']//h1")[0].text_content(), NOTICE_TEXTS['en']['title'])
        images = page.xpath("//div[@id='wrap']//img[contains(@src, '/static/notice/en.png')]")
        self.assertEqual(len(images), 1)
        response = self.url_open(images[0].get('src'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['Content-Type'], 'image/png')

        page = self._get_page('/legal-guarantee?notice_lang=es')
        self.assertEqual(
            page.xpath("//div[@id='wrap']//h1")[0].text_content(), NOTICE_TEXTS['es']['title'])
        self.assertEqual(
            page.xpath("//nav//a[@aria-current='true' and @lang]/@lang"), ['es'])

        page = self._get_page('/legal-guarantee?notice_lang=<script>')
        self.assertEqual(
            page.xpath("//div[@id='wrap']//h1")[0].text_content(), NOTICE_TEXTS['en']['title'])

    @mute_logger('odoo.http')
    def test_settings_link(self):
        """ The link of the settings opens the page of the website that is chosen there. """
        other_website = self.env['website'].create({'name': "Other shop"})
        self.website.myndaris_guarantee_enabled = False
        settings = self.env['res.config.settings'].create({'website_id': other_website.id})
        action = settings.action_myndaris_view_notice()
        self.assertEqual(action['type'], 'ir.actions.act_url')

        self.authenticate('admin', 'admin')
        self.assertEqual(self.url_open('/legal-guarantee').status_code, 404)
        page = self._get_page(action['url'])
        self.assertEqual(
            page.xpath("//div[@id='wrap']//h1")[0].text_content(), NOTICE_TEXTS['en']['title'])

    @mute_logger('odoo.http')
    def test_disabled(self):
        self.website.write({
            'myndaris_guarantee_enabled': False, 'myndaris_guarantee_in_footer': True})
        page = self._get_page(self.product_url)
        self.assertFalse(page.xpath(NOTICE_LINK))
        self.assertFalse(page.xpath(GARAN_LINK))
        self.assertFalse(page.xpath("//div[@id='o_myndaris_notice_modal']"))
        self.assertEqual(self.url_open('/legal-guarantee').status_code, 404)
