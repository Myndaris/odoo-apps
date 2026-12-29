from odoo.addons.website_sale.tests.common import WebsiteSaleCommon


class LegalGuaranteeCommon(WebsiteSaleCommon):
    # The tests change products and websites, not only what a salesman can change.
    _test_user_groups = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website.write({
            'myndaris_guarantee_enabled': True,
            'myndaris_guarantee_on_product': True,
            'myndaris_guarantee_in_checkout': True,
            'myndaris_guarantee_in_footer': True,
            'myndaris_guarantee_in_email': True,
            'myndaris_guarantee_link_text': False,
            'myndaris_guarantee_fallback_lang': False,
        })
        cls.garan_values = {
            'myndaris_garan_years': 5,
            'myndaris_garan_brand': "Acme",
            'myndaris_garan_model': "WM-500",
        }
        cls.garan_product = cls._create_product(name="Washing machine", **cls.garan_values)
