import base64
import io
from unittest.mock import patch

import lxml.html
from PIL import Image

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import Form, HttpCase, TransactionCase, new_test_user, tagged
from odoo.tools import BinaryBytes

LAYOUTS = ('standard', 'wave', 'bubble', 'folder', 'center', 'compact', 'dual', 'lines')


def make_image(width, height):
    stream = io.BytesIO()
    Image.new('RGB', (width, height), '#2F6B3C').save(stream, 'PNG')
    return BinaryBytes(stream.getvalue())


class PdfLogoCommon:

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env['res.company'].create({'name': "Olive & Oak", 'logo': make_image(800, 800)})
        cls.env.user.write({'company_ids': [(4, cls.company.id)], 'company_id': cls.company.id})
        cls.env = cls.env(context=dict(cls.env.context, allowed_company_ids=cls.company.ids))
        cls.company = cls.company.with_env(cls.env)
        cls.report = cls.env.ref('web.action_report_externalpreview')
        cls.paperformat = cls.env.ref('base.paperformat_euro')
        cls.company.paperformat_id = cls.paperformat

    def set_logo(self, layout='dual', image=None, **values):
        self.company.write({
            'external_report_layout_id': self.env.ref(f'web.external_layout_{layout}').id,
            **({'logo': make_image(*image)} if image else {}),
            **{f'myndaris_logo_{name}': value for name, value in values.items()},
        })

    def set_drawing(self, attributes):
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" {attributes}><rect width="9" height="9"/></svg>'
        self.company.logo = BinaryBytes(svg.encode())

    def get_css(self):
        return str(self.env['res.company']._myndaris_get_logo_css())

    def get_paper_arguments(self, report=None):
        """Return the paper arguments that the PDF engine reads in the document, without running it."""
        report = report or self.report
        html = report._render_qweb_html(report, report.env.company.ids, data={'report_type': 'pdf'})[0]
        root = lxml.html.fromstring(report._myndaris_adapt_to_logo(html))
        return {name: value for name, value in root.items() if name.startswith('data-report-')}


@tagged('post_install', '-at_install')
class TestPdfLogo(PdfLogoCommon, TransactionCase):

    def test_nothing_changes_by_default(self):
        self.assertEqual(self.company.myndaris_logo_size, 'normal')
        self.assertEqual(self.company.myndaris_logo_side, 'layout')
        self.assertFalse(self.get_css())
        self.assertFalse(self.get_paper_arguments())

    def test_presets_go_from_small_to_extra_large(self):
        for layout in LAYOUTS:
            widths = []
            for size in ('small', 'large', 'xlarge'):
                self.set_logo(layout, size=size)
                css = self.get_css()
                self.assertIn(f'.header.o_company_{self.company.id}_layout img', css)
                widths.append(int(css.split('{width: ')[1].split('px')[0]))
            self.assertEqual(widths, sorted(set(widths)), layout)

    def test_custom_size_in_millimeters(self):
        self.set_logo(size='custom', height=30, width=100)
        self.assertIn('{width: 133px; height: auto;', self.get_css(), "30 mm at the scale of the PDF")
        self.set_logo(size='custom', height=30, width=20)
        self.assertIn('{width: 89px; height: auto;', self.get_css(), "The width is also a limit")
        self.paperformat.dpi = 180
        self.assertIn('{width: 177px; height: auto;', self.get_css(), "Same paper size with other resolution")

    def test_wide_logo_takes_a_bigger_column(self):
        self.set_logo('center', image=(1600, 200), size='xlarge')
        css = self.get_css()
        self.assertIn('{width: 329px; height: auto;', css)
        self.assertIn('> td:nth-child(2) {width: 42.0%', css, "The column of the logo grows")
        self.assertIn('> td {width: 29.0%', css, "The columns beside it shrink")

    def test_logo_never_reaches_the_address(self):
        self.set_logo('standard', image=(1600, 200), size='custom', height=100, width=190)
        width = int(self.get_css().split('{width: ')[1].split('px')[0])
        self.assertLess(width * 0.2254, 115, "It leaves two fifths of the width to the company details")
        self.assertGreater(width * 0.2254, 100)

    def test_small_image_is_enlarged(self):
        self.set_logo('dual', image=(60, 60), size='large')
        self.assertIn('{width: 166px; height: auto;', self.get_css())

    def test_small_never_enlarges(self):
        self.set_logo('dual', image=(60, 60), size='small')
        self.assertIn('{width: 42px; height: auto;', self.get_css())

    def test_drawing(self):
        self.set_logo('dual', size='custom', height=60, width=60)
        for attributes, size in (
            ('viewBox="0 0 10 10"', 'width: 266px; height: 266px;'),
            ('viewBox="-5, -5, 20, 10" width="100%" height="100%"', 'width: 266px; height: 133px;'),
            ('width="10mm" height="2cm"', 'width: 133px; height: 266px;'),
            ('width="30" height="10px" viewBox="0 0 0 0"', 'width: 266px; height: 89px;'),
        ):
            with self.subTest(attributes=attributes):
                self.set_drawing(attributes)
                self.assertIn(size, self.get_css())
        self.assertIn("60 × 20 mm", self.env['base.document.layout'].create({}).myndaris_logo_info)

    def test_drawing_has_its_measures_in_the_pdf(self):
        self.set_logo('dual', size='custom', height=60, width=60)
        for attributes, size in (
            ('viewBox="0 0 20 10"', b'width="266" height="133"'),
            ('viewBox="0 0 20 10" width="50" height="50"', b'width="266" height="133"'),
            ('width="20" height="10"', b'width="20" height="10"'),
        ):
            with self.subTest(attributes=attributes):
                self.set_drawing(attributes)
                html = self.report._render_qweb_html(self.report, self.company.ids, data={'report_type': 'pdf'})[0]
                page = self.report._myndaris_adapt_to_logo(html)
                self.assertIn(size, base64.b64decode(page.split(b'svg+xml;base64,')[1].split(b'"')[0]))
        self.company.myndaris_logo_size = 'normal'
        html = self.report._render_qweb_html(self.report, self.company.ids, data={'report_type': 'pdf'})[0]
        self.assertEqual(self.report._myndaris_adapt_to_logo(html), html)

    def test_small_drawing_is_not_enlarged(self):
        self.set_drawing('width="40" height="40"')
        self.set_logo('dual', size='small')
        self.assertIn('width: 28px; height: 28px;', self.get_css())

    def test_drawing_without_measures(self):
        self.set_logo('dual', size='custom', height=60, width=60)
        for attributes in ('', 'width="100%" height="auto"', 'viewBox="0 0 1 9000"', 'viewBox="none"'):
            with self.subTest(attributes=attributes):
                self.set_drawing(attributes)
                self.assertIn('{max-width: 266px; max-height: 266px;}', self.get_css())
        info = self.env['base.document.layout'].create({}).myndaris_logo_info
        self.assertNotIn("On paper", info, "Its size cannot be known")
        self.assertIn("lower", info)

    def test_company_without_logo(self):
        self.company.logo = False
        self.set_logo('dual', size='xlarge', side='right')
        self.assertFalse(self.get_css())
        self.assertFalse(self.get_paper_arguments())

    def test_side_of_the_logo(self):
        self.set_logo('dual', side='right')
        css = self.get_css()
        self.assertIn('> table {direction: rtl;', css)
        self.assertNotIn('img', css, "The size does not change")
        self.set_logo('dual', side='left')
        self.assertIn('> table {direction: ltr;', self.get_css())
        self.set_logo('lines', side='left')
        self.assertIn('> table {direction: rtl;', self.get_css(), "This layout has the logo in the last column")
        for layout in ('bubble', 'center', 'compact'):
            self.set_logo(layout, side='right')
            self.assertFalse(self.get_css(), "This layout keeps the place of the logo")

    def test_text_goes_down_only_when_it_is_needed(self):
        self.set_logo('dual', size='large')
        self.assertFalse(self.get_paper_arguments(), "It fits in the header")
        self.set_logo('dual', size='custom', height=60, width=60)
        arguments = self.get_paper_arguments()
        extra = float(arguments['data-report-margin-top']) - self.paperformat.margin_top
        self.assertGreater(extra, 15)
        self.assertEqual(float(arguments['data-report-header-spacing']) - self.paperformat.header_spacing, extra)

    def test_text_goes_down_when_the_address_is_under_the_logo(self):
        self.set_logo('bubble', size='custom', height=30, width=60)
        extra = float(self.get_paper_arguments()['data-report-margin-top']) - self.paperformat.margin_top
        self.assertEqual(extra, 20, "The logo of Odoo measures 10.8 mm in this layout")

    def test_tagline_counts(self):
        self.set_logo('wave', size='custom', height=40, width=60)
        self.assertFalse(self.get_paper_arguments())
        self.company.report_header = '<p>Handmade furniture</p>'
        self.assertTrue(self.get_paper_arguments())

    def test_documents_without_logo_do_not_move(self):
        self.set_logo('dual', size='custom', height=60, width=60)
        self.env['ir.ui.view'].create({
            'name': 'Label', 'type': 'qweb', 'key': 'myndaris_pdf_logo.test_label',
            'arch': '<t t-name="test_label"><t t-call="web.basic_layout"><p>Label</p></t></t>',
        })
        label = self.env['ir.actions.report'].create({
            'name': 'Label', 'model': 'res.company', 'report_type': 'qweb-pdf',
            'report_name': 'myndaris_pdf_logo.test_label',
        })
        self.assertFalse(self.get_paper_arguments(label))
        self.assertFalse(self.get_paper_arguments(self.env.ref('web.action_report_internalpreview')))
        self.assertTrue(self.get_paper_arguments())

    def test_documents_of_other_companies_do_not_move(self):
        other = self.env['res.company'].create({'name': "Second", 'logo': make_image(500, 500)})
        self.env.user.write({'company_ids': [(4, other.id)]})
        self.set_logo('dual', size='custom', height=60, width=60)
        self.assertFalse(self.get_paper_arguments(self.report.with_company(other)))
        self.assertTrue(self.get_paper_arguments())

    def test_paper_format_without_shrinking(self):
        self.set_logo('dual', size='custom', height=60, width=60)
        shrunk = self.get_paper_arguments()
        self.paperformat.disable_shrinking = True
        self.assertIn('{width: 213px; height: auto;', self.get_css(), "Each pixel is bigger on paper")
        extra = float(self.get_paper_arguments()['data-report-margin-top']) - self.paperformat.margin_top
        self.assertGreaterEqual(extra, float(shrunk['data-report-margin-top']) - self.paperformat.margin_top)

    def test_paper_format_of_the_report(self):
        self.set_logo('dual', size='custom', height=60, width=60)
        usual = float(self.get_paper_arguments()['data-report-margin-top'])
        self.report.paperformat_id = self.paperformat.copy({'dpi': 60})
        self.assertGreater(float(self.get_paper_arguments()['data-report-margin-top']), usual, "A bigger logo")

    def test_margins_of_the_report_are_kept(self):
        self.set_logo('dual', size='custom', height=60, width=60)
        html = self.report._myndaris_adapt_to_logo(
            b'<html data-report-margin-top="70" data-report-header-spacing="60"><body>'
            b'<div class="header o_company_%d_layout"/></body></html>' % self.company.id)
        extra = float(self.get_paper_arguments()['data-report-margin-top']) - self.paperformat.margin_top
        self.assertIn(b'data-report-margin-top="%d"' % (70 + extra), html)
        self.assertIn(b'data-report-header-spacing="%d"' % (60 + extra), html)
        self.assertEqual(html.count(b'data-report-margin-top'), 1)

    def test_background_of_the_header_grows(self):
        self.set_logo('folder')
        self.assertEqual(self.company._myndaris_get_background_height('174'), '174')
        self.set_logo('folder', size='custom', height=60, width=60)
        self.assertGreater(int(self.company._myndaris_get_background_height('174')), 300)

    def test_letters_by_post_keep_the_logo_of_odoo(self):
        self.set_logo('dual', size='custom', height=60, width=60, side='right')
        report = self.report.with_context(snailmail_layout=True)
        self.assertFalse(report.env['res.company']._myndaris_get_logo_css())
        html = b'<html><div class="header o_company_%d_layout"/></html>' % self.company.id
        self.assertEqual(report._myndaris_adapt_to_logo(html), html)

    def test_companies_are_independent(self):
        other = self.env['res.company'].create({'name': "Second", 'logo': make_image(500, 500)})
        self.set_logo('dual', size='large')
        self.assertNotIn(f'o_company_{other.id}_layout', self.get_css())
        other.write({'myndaris_logo_size': 'small'})
        self.assertIn(f'o_company_{other.id}_layout', self.get_css())
        self.assertIn(f'o_company_{self.company.id}_layout', self.get_css())

    def test_limits_of_the_millimeters(self):
        for values in ({'height': 4}, {'height': 101}, {'width': 9}, {'width': 191}):
            with self.assertRaises(ValidationError), self.cr.savepoint():
                self.set_logo(size='custom', **{'height': 30, 'width': 60, **values})
        self.set_logo(size='normal', height=0)

    def test_layout_window(self):
        with Form(self.env['base.document.layout']) as wizard:
            wizard.report_layout_id = self.env.ref('web.report_layout_dual')
            normal = wizard.preview
            wizard.myndaris_logo_size = 'custom'
            wizard.myndaris_logo_height = 60
            self.assertNotEqual(wizard.preview, normal)
            self.assertIn('img[class*="o_company_logo"] {width: 266px;', wizard.preview)
            self.assertIn("60 × 60 mm", wizard.myndaris_logo_info)
            self.assertIn("lower", wizard.myndaris_logo_info)
            wizard.myndaris_logo_side = 'right'
            self.assertIn('{direction: rtl;', wizard.preview)
            self.assertFalse(self.get_css(), "Nothing is saved yet")
        self.assertEqual(self.company.myndaris_logo_size, 'custom')
        self.assertEqual(self.company.myndaris_logo_height, 60)
        self.assertEqual(self.company.myndaris_logo_side, 'right')

    def test_warning_for_small_images(self):
        self.set_logo('dual', image=(80, 80), size='xlarge')
        wizard = self.env['base.document.layout'].create({})
        self.assertIn("blurry", wizard.myndaris_logo_info)

    def test_general_settings(self):
        settings = self.env['res.config.settings'].create({})
        settings.myndaris_logo_size = 'large'
        settings.execute()
        self.assertEqual(self.company.myndaris_logo_size, 'large')

    def test_general_settings_know_if_the_logo_has_sides(self):
        self.set_logo('dual')
        self.assertTrue(self.env['res.config.settings'].create({}).myndaris_logo_has_sides)
        self.set_logo('center')
        settings = self.env['res.config.settings'].create({})
        self.assertFalse(settings.myndaris_logo_has_sides, "This layout keeps the place of the logo")

    def test_the_choices_cannot_be_empty(self):
        for model in ('base.document.layout', 'res.config.settings'):
            fields = self.env[model].fields_get(['myndaris_logo_size', 'myndaris_logo_side'], ['required'])
            self.assertTrue(all(field['required'] for field in fields.values()), model)

    def test_only_administrators_change_the_logo(self):
        user = new_test_user(self.env, 'logo_user', company_id=self.company.id, company_ids=[(6, 0, self.company.ids)])
        with self.assertRaises(AccessError):
            self.company.with_user(user).myndaris_logo_size = 'large'


@tagged('post_install', '-at_install')
class TestPdfLogoPages(PdfLogoCommon, HttpCase):

    def test_html_document(self):
        new_test_user(self.env, 'logo_reader', password='logo_reader', company_id=self.company.id,
                      company_ids=[(6, 0, self.company.ids)])
        self.set_logo('folder', size='custom', height=60, width=60)
        self.authenticate('logo_reader', 'logo_reader')
        page = self.url_open(f'/report/html/web.preview_externalreport/{self.company.id}')
        self.assertEqual(page.status_code, 200)
        self.assertIn(f'.header.o_company_{self.company.id}_layout img', page.text)

    def test_pdf_header(self):
        self.set_logo('wave', size='custom', height=60, width=60)
        calls = []

        def run(self, engine_name, bodies, *args, **kwargs):
            calls.append((bodies, kwargs))
            return b'%PDF-1.4'
        report_class = self.env.registry['ir.actions.report']
        with patch.object(report_class, '_run_pdf_engine_without_processing', run), \
                patch.object(report_class, 'get_pdf_engine_state', lambda self, engine_name: 'ok'):
            self.env['ir.actions.report'].with_context(force_report_rendering=True)._render_qweb_pdf(
                self.report, self.company.ids)
        bodies, arguments = calls[0]
        self.assertIn('{width: 266px; height: auto;', arguments['header'])
        self.assertNotIn('{width: 266px; height: auto;', bodies[0], "The style is only where the logo is")
        self.assertGreater(float(arguments['specific_paperformat_args']['data-report-margin-top']), 52)
