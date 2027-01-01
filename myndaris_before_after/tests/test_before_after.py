from lxml import etree, html

from odoo.addons.http_routing.tests.common import MockRequest
from odoo.tests import HttpCase, tagged
from odoo.tools.mail import html_sanitize
from odoo.tools.misc import file_open

COMPARISON = "//div[@data-snippet='s_myndaris_before_after']"
CREDIT = (
    '<div class="o_myndaris_ba_credit o_not_editable"><a href="https://myndaris.com/" target="_blank"'
    ' rel="nofollow noopener">Powered by Myndaris</a></div>'
)


def by_class(element, name):
    return element.xpath(f".//*[contains(concat(' ', @class, ' '), ' {name} ')]")


@tagged('post_install', '-at_install')
class TestBeforeAfter(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.website = cls.env['website'].search([], limit=1, order='sequence, id')
        with MockRequest(cls.env, website=cls.website):
            cls.snippets = html.fromstring(str(cls.env['ir.ui.view'].render_public_asset('website.snippets')))

    def _get_block(self, name):
        """ A block as the website editor receives it. """
        block, = self.snippets.xpath(f"//*[@data-oe-type='snippet']/*[@data-snippet='{name}']")
        return html.fromstring(html.tostring(block, encoding='unicode', with_tail=False))

    def _create_page(self, content):
        """ A published page that has these blocks, as the editor leaves it. """
        content = etree.tostring(content, encoding='unicode')
        return self.env['website.page'].create({
            'name': "Projects",
            'type': 'qweb',
            'url': '/before-after-test',
            'website_id': self.website.id,
            'is_published': True,
            'key': 'myndaris_before_after.test_page',
            'arch': f"""
                <t name="Projects" t-name="myndaris_before_after.test_page">
                    <t t-call="website.layout">
                        <div id="wrap" class="oe_structure oe_empty">{content}</div>
                    </t>
                </t>""",
        })

    def _open(self, url='/before-after-test'):
        response = self.url_open(url, timeout=60)
        self.assertEqual(response.status_code, 200)
        return html.fromstring(response.content)

    def test_blocks_offered_in_the_editor(self):
        for name, comparisons in (('s_myndaris_before_after_section', 1), ('s_myndaris_before_after_gallery', 3)):
            with self.subTest(block=name):
                block, = self.snippets.xpath(f"//section[@data-snippet='{name}']")
                self.assertEqual(len(block.xpath('.' + COMPARISON)), comparisons)
                self.assertEqual(block.getparent().get('data-o-group'), 'images')
                self.assertIn('before', block.getparent().get('data-oe-keywords'))
        # The small one, to drop it next to a text.
        alone, = self.snippets.xpath("//*[@data-oe-type='snippet']/div[@data-snippet='s_myndaris_before_after']")
        with file_open(alone.getparent().get('data-oe-thumbnail').lstrip('/'), 'rb') as file:
            self.assertTrue(file.read())

    def test_structure_of_a_comparison(self):
        for comparison in self._get_block('s_myndaris_before_after_gallery').xpath('.' + COMPARISON):
            self.assertIn('--o_myndaris_ba_position: 50%', comparison.get('style'))
            before, after = comparison.xpath('.//img')
            self.assertIn('o_myndaris_ba_before', before.get('class').split())
            self.assertIn('o_myndaris_ba_after', after.get('class').split())
            self.assertTrue(before.get('alt') and after.get('alt'))
            # The editor knows that these descriptions belong to the place, and not to the photo.
            for photo in (before, after):
                self.assertEqual(photo.get('data-myndaris-ba-alt'), photo.get('alt'))
            handle, = by_class(comparison, 'o_myndaris_ba_handle')
            self.assertEqual(handle.get('aria-hidden'), 'true')

    def test_labels_can_be_translated(self):
        """ Odoo does not let translate what is inside an element that cannot be edited. """
        comparison = self._get_block('s_myndaris_before_after')
        labels = by_class(comparison, 'o_myndaris_ba_label')
        self.assertEqual([label.text_content() for label in labels], ["Before", "After"])
        for label in labels:
            self.assertFalse(label.xpath("ancestor::*[contains(@class, 'o_not_editable')]"))

    def test_sample_photos(self):
        block = self._get_block('s_myndaris_before_after_gallery')
        sources = block.xpath('.//img/@src')
        self.assertEqual(len(set(sources)), 6, "Each comparison has its own photos")
        for source in sources:
            with self.subTest(photo=source), file_open(source.lstrip('/'), 'rb') as file:
                data = file.read()
                self.assertTrue(data.startswith(b'\xff\xd8'), "It must be a JPEG file")
                self.assertLess(len(data), 300_000, "A heavy photo makes the page slow")

    def test_no_credit_by_default(self):
        for name in ('s_myndaris_before_after', 's_myndaris_before_after_section', 's_myndaris_before_after_gallery'):
            with self.subTest(block=name):
                block = html.tostring(self._get_block(name), encoding='unicode')
                self.assertNotIn('o_myndaris_ba_credit', block)
                self.assertNotIn('Powered by', block)
                self.assertNotIn('https://', block)

    def test_page_for_visitors(self):
        self._create_page(self._get_block('s_myndaris_before_after_section'))
        page = self._open()
        comparison, = page.xpath(COMPARISON)
        self.assertEqual(len(comparison.xpath('.//img')), 2)
        self.assertEqual(len(by_class(comparison, 'o_myndaris_ba_grip')), 1)
        self.assertFalse(page.xpath("//a[contains(@href, 'myndaris.com')]"))

    def test_editor_saves_the_options(self):
        page = self._create_page(self._get_block('s_myndaris_before_after'))
        saved = self._get_block('s_myndaris_before_after')
        saved.classes.update({'o_myndaris_ba_vertical', 'o_myndaris_ba_hover', 'o_myndaris_ba_labels_none'})
        saved.set('style', '--o_myndaris_ba_position: 30%;')
        saved.append(html.fragment_fromstring(CREDIT))
        content = html.tostring(saved, encoding='unicode')
        page.view_id.with_context(website_id=self.website.id).save(
            f'<div id="wrap" class="oe_structure oe_empty">{content}</div>', "//div[@id='wrap']")
        document = self._open()
        comparison, = document.xpath(COMPARISON)
        self.assertTrue({'o_myndaris_ba_vertical', 'o_myndaris_ba_hover', 'o_myndaris_ba_labels_none'} <= set(comparison.classes))
        self.assertIn('--o_myndaris_ba_position: 30%', comparison.get('style'))
        link, = document.xpath("//a[contains(@href, 'myndaris.com')]")
        self.assertEqual(link.text, "Powered by Myndaris")
        self.assertEqual(link.get('href'), 'https://myndaris.com/')
        self.assertEqual(link.get('rel'), 'nofollow noopener')
        self.assertEqual(link.get('target'), '_blank')

    def test_translated_page(self):
        spanish = self.env['res.lang']._activate_lang('es_ES')
        self.website.language_ids += spanish
        page = self._create_page(self._get_block('s_myndaris_before_after'))
        page.view_id.update_field_translations('arch_db', {
            'es_ES': {"Before": "Antes", "After": "Después", "Before the work": "Antes de la obra"},
        })
        comparison, = self._open(f'/{spanish.url_code}/before-after-test').xpath(COMPARISON)
        labels = by_class(comparison, 'o_myndaris_ba_label')
        self.assertEqual([label.text_content() for label in labels], ["Antes", "Después"])
        self.assertEqual(comparison.xpath('.//img/@alt'), ["Antes de la obra", "After the work"])

    def test_block_in_another_language(self):
        """ The mark of the descriptions is in the language of the page too, or the editor would not know them. """
        self.env['res.lang']._activate_lang('es_ES')
        view = self.env.ref('myndaris_before_after.s_myndaris_before_after')
        view.update_field_translations('arch_db', {
            'es_ES': {"Before the work": "Antes de la obra", "After the work": "Después de la obra"},
        })
        block = html.fromstring(str(self.env['ir.qweb'].with_context(lang='es_ES')._render(view.key)))
        descriptions = ["Antes de la obra", "Después de la obra"]
        self.assertEqual(block.xpath('.//img/@alt'), descriptions)
        self.assertEqual(block.xpath('.//img/@data-myndaris-ba-alt'), descriptions)

    def test_block_in_a_text_field(self):
        """ The block can also be dropped in the description of a product or of an event. """
        block = html.tostring(self._get_block('s_myndaris_before_after'), encoding='unicode')
        clean = html.fromstring(html_sanitize(block, sanitize_attributes=False, sanitize_form=False))
        self.assertIn('--o_myndaris_ba_position', clean.get('style'))
        self.assertEqual(len(by_class(clean, 'o_myndaris_ba_photo')), 2)
        self.assertEqual(len(by_class(clean, 'o_myndaris_ba_label')), 2)

    def test_styles_and_scripts_are_loaded(self):
        self._create_page(self._get_block('s_myndaris_before_after'))
        page = self._open()
        styles = ''.join(
            self.url_open(href, timeout=120).text
            for href in page.xpath("//link[@rel='stylesheet']/@href") if 'web.assets_frontend' in href
        )
        self.assertIn('.s_myndaris_before_after', styles)
        self.assertRegex(styles, r'aspect-ratio:\s*1\.77', "The proportions must be calculated")
        bundle = self.env['ir.qweb']._get_asset_bundle('web.assets_frontend', css=False, js=True)
        self.assertEqual(
            [asset.url for asset in bundle.javascripts if 'myndaris_before_after' in asset.url],
            [f'/myndaris_before_after/static/src/js/{name}.js' for name in ('slider', 'before_after')],
        )
