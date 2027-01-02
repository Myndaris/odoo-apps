import io

from lxml import html
from PIL import Image

from odoo.tools import BinaryBytes
from odoo.tools.pdf import PdfFileWriter


class FlipbookMixin:
    _test_user_groups = None

    @classmethod
    def _make_pdf(cls, pages=3, password=None):
        writer = PdfFileWriter()
        for _page in range(pages):
            writer.add_blank_page(200, 300)
        if password:
            writer.encrypt(password)
        stream = io.BytesIO()
        writer.write(stream)
        return stream.getvalue()

    @classmethod
    def _make_image(cls, width=600, height=900, color='#336699'):
        stream = io.BytesIO()
        Image.new('RGB', (width, height), color).save(stream, 'JPEG')
        return stream.getvalue()

    @classmethod
    def _to_field(cls, data):
        return BinaryBytes(data)

    @classmethod
    def _create_flipbook(cls, name="Spring Catalog", data=None, **values):
        return cls.env['myndaris.flipbook'].create({
            'name': name,
            'pdf': cls._to_field(data or cls._make_pdf()),
            'pdf_name': 'catalog.pdf',
            'is_published': True,
            **values,
        })

    def _get(self, url, status=200, **kwargs):
        response = self.url_open(url, timeout=60, **kwargs)
        self.assertEqual(response.status_code, status, url)
        return response

    def _get_page(self, url):
        return html.fromstring(self._get(url).content)

    def _find(self, page, class_name):
        return page.xpath('//*[contains(concat(" ", normalize-space(@class), " "), " %s ")]' % class_name)
