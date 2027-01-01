from lxml import html

from odoo.tools import BinaryBytes


class DownloadsMixin:
    _test_user_groups = None

    @classmethod
    def _create_file(cls, content=b'First edition', filename='manual.pdf', **values):
        return {'file': BinaryBytes(content), 'filename': filename, **values}

    @classmethod
    def _create_document(cls, name="Pump Manual", file=None, **values):
        return cls.env['myndaris.download'].create({
            'name': name,
            'is_published': True,
            'version_ids': [(0, 0, file or cls._create_file())],
            **values,
        })

    def _get(self, url, status=200, **kwargs):
        response = self.url_open(url, timeout=60, **kwargs)
        self.assertEqual(response.status_code, status, url)
        return html.fromstring(response.content)

    def _find(self, page, class_name):
        return page.xpath('//*[contains(concat(" ", normalize-space(@class), " "), " %s ")]' % class_name)

    def _get_names(self, page):
        """ Return the titles of the documents of a page, without their state. """
        return [title.xpath('./a')[0].text_content() for title in self._find(page, 'o_myndaris_download_title')]
