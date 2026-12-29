from urllib.parse import quote

from odoo import api, fields, models

from .notice_texts import NOTICE_TEXTS

NOTICE_FILES = 'myndaris_legal_guarantee_notice/static/notice'
# The official SVG file in English draws its QR code with an embedded bitmap, which the browser blocks
# because Odoo serves pictures with the header "Content-Security-Policy: default-src 'none'". That
# one is a PNG picture made from the same file; the others are the original vector files.
NOTICE_PNG_LANGUAGES = {'en'}
# Languages without an official version whose speakers mostly read one that has it.
RELATED_LANGUAGES = {'ca': 'es', 'eu': 'es', 'gl': 'es'}
# Address of the QR code of the harmonised label (Annex II to Regulation (EU) 2025/1960).
GARAN_INFORMATION_URL = 'https://europa.eu/youreurope/commercial-guarantee-durability/index.htm'


class Website(models.Model):
    _inherit = 'website'

    myndaris_guarantee_enabled = fields.Boolean(
        string="Legal Guarantee Notice and GARAN Label", default=True)
    myndaris_guarantee_on_product = fields.Boolean(
        string="Notice on the Product Page", default=True)
    myndaris_guarantee_in_checkout = fields.Boolean(
        string="Notice in the Cart and at Checkout", default=True)
    myndaris_guarantee_in_footer = fields.Boolean(
        string="Notice in the Footer of Every Page", default=True)
    myndaris_guarantee_in_email = fields.Boolean(
        string="Attach Them to the Order Confirmation Email", default=True)
    myndaris_guarantee_link_text = fields.Char(
        string="Text of the Link to the Notice", translate=True)
    myndaris_guarantee_fallback_lang = fields.Selection(
        selection='_selection_myndaris_guarantee_lang',
        string="Notice for Other Languages")

    @api.model
    def _selection_myndaris_guarantee_lang(self):
        return [(lang, texts['name']) for lang, texts in NOTICE_TEXTS.items()]

    def _myndaris_get_notice_lang(self, lang_code):
        """ Return the official language in which the notice is shown to a customer.

        :param str lang_code: code of the language of the customer, such as `es_MX`
        """
        self.ensure_one()

        def get_official_lang(code):
            lang = (code or '').split('_')[0].lower()
            return lang if lang in NOTICE_TEXTS else None

        language = (lang_code or '').split('_')[0].lower()
        return (
            get_official_lang(lang_code)
            or RELATED_LANGUAGES.get(language)
            or self.myndaris_guarantee_fallback_lang
            or get_official_lang(self.default_lang_id.code)
            or 'en'
        )

    def _myndaris_get_notice(self, lang=None):
        """ Return what is needed to show the official notice.

        :param str lang: one of the languages of the notice, by default the one of the customer
        """
        self.ensure_one()
        if lang not in NOTICE_TEXTS:
            lang = self._myndaris_get_notice_lang(self.env.lang)
        texts = NOTICE_TEXTS[lang]
        extension = 'png' if lang in NOTICE_PNG_LANGUAGES else 'svg'
        return {
            **texts,
            'lang': lang,
            'image_url': f'/{NOTICE_FILES}/{lang}.{extension}',
            'pdf_url': f'/{NOTICE_FILES}/{lang}.pdf',
            'pdf_path': f'{NOTICE_FILES}/{lang}.pdf',
            # The short address printed on the notice leads to the same page as its QR code.
            'information_url': f"https://{quote(texts['address'])}",
        }

    @api.model
    def _myndaris_get_notice_languages(self):
        return [{'lang': lang, 'name': texts['name']} for lang, texts in NOTICE_TEXTS.items()]

    @api.model
    def _myndaris_get_garan_information_url(self):
        return GARAN_INFORMATION_URL
