import io
from unittest.mock import patch

from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tools.pdf import OdooPdfFileReader, OdooPdfFileWriter, merge_pdf

from odoo.addons.myndaris_pdf_checkup.models import pdf_checkup
from odoo.addons.myndaris_pdf_checkup.tools import checks
from odoo.addons.myndaris_pdf_checkup.tools.address import Answer
from odoo.addons.myndaris_pdf_checkup.tools.engine import Engine, get_engine_error
from odoo.addons.myndaris_pdf_checkup.tools.pdf_content import (
    MARKER, STYLE_BUNDLE, PdfContent, add_marker, is_without_styles, read_pdf,
)

from .common import IMAGE, PdfCheckupCase, make_pdf


@tagged('post_install', '-at_install')
class TestPdfCheckup(PdfCheckupCase):

    def apply_fix(self, checkup, code):
        """Press the button of a result and confirm."""
        line = self.get_line(checkup, code)
        action = line.action_fix()
        fix = self.env[action['res_model']].with_user(self.admin).with_context(**action['context']).create({})
        self.assertTrue(fix.explanation and fix.undo_text)
        result = fix.action_apply()
        self.assertEqual(result['type'], 'ir.actions.server')
        self.assertEqual(result['context']['active_id'], checkup.id)
        return fix

    def test_read_pdf(self):
        pdf = read_pdf(make_pdf("Two words"))
        self.assertEqual((pdf.pages, pdf.width, pdf.height, pdf.text_length), (1, 210, 297, 8))
        self.assertIn(checks.TEST_IMAGE_SIZE, pdf.images)
        self.assertIn('Helvetica', pdf.fonts)
        self.assertFalse(pdf.without_styles or pdf.is_blank)
        self.assertTrue(read_pdf(make_pdf(styles=False)).without_styles)
        self.assertTrue(read_pdf(make_pdf(text='', image=False)).is_blank)

    def test_mark_survives_when_odoo_saves_the_pdf_again(self):
        """Odoo splits and joins the files printed together, and attaches the electronic invoice to the PDF."""
        for styles in (True, False):
            content = make_pdf(styles=styles)
            reader = OdooPdfFileReader(io.BytesIO(content), strict=False)
            writer = OdooPdfFileWriter()
            writer.clone_reader_document_root(reader)
            writer.add_attachment('invoice.xml', b'<Invoice/>', subtype='text/xml')
            with_attachment = io.BytesIO()
            writer.write(with_attachment)
            joined = merge_pdf([make_pdf(), content])
            for saved_again in (joined, merge_pdf([joined]), with_attachment.getvalue()):
                self.assertEqual(is_without_styles(saved_again), not styles)
                self.assertEqual(read_pdf(saved_again).without_styles, not styles)

    def test_mark_only_goes_with_its_style_sheet(self):
        body = f'<html><head><link href="/web/assets/1/{STYLE_BUNDLE}.min.css"/></head><body><p>&lt;/body&gt;</p></body></html>'
        marked = add_marker(body)
        self.assertEqual(marked, body.replace('</body></html>', f'{MARKER}</body></html>'))
        self.assertEqual(add_marker(marked), marked)
        other = '<html><body>Another style sheet</body></html>'
        self.assertEqual(add_marker(other), other)

    def test_everything_right(self):
        self.set_parameter('web.base.url.freeze', 'True')
        with patch.object(checks.PdfChecks, 'explain_font'):
            checkup = self.run_checkup()
        self.assertFalse(checkup.line_ids.filtered(lambda line: line.state == 'error'))
        for code in ('engine', 'address', 'sample', 'images', 'speed'):
            self.assertEqual(self.get_line(checkup, code).state, 'ok', code)
        self.assertTrue(checkup.sample_pdf)
        self.assertFalse(checkup.fixed_pdf)
        self.assertTrue(checkup.check_date and checkup.figure_time and checkup.figure_size)

    def test_unreachable_address_with_solution(self):
        good = 'http://127.0.0.1:8069'
        checkup = self.run_checkup(
            answers={good: self.answer_well}, printed={'': make_pdf(styles=False), good: make_pdf()},
            others=['http://bad.example.com', good])
        self.assertEqual(checkup.state, 'error')
        self.assertEqual(checkup.headline, "Your PDFs come out without design")
        self.assertEqual(checkup.problem_ids[0].code, 'address')
        line = self.get_line(checkup, 'address')
        self.assertEqual((line.fix_code, line.fix_value), ('report_url', good))
        self.assertTrue(checkup.sample_pdf and checkup.fixed_pdf)
        self.assertNotIn('erp.example.com', checkup.summary)

        fix = self.apply_fix(checkup, 'address')
        self.assertEqual((fix.old_text, fix.new_text), ("The usual address of Odoo", good))
        self.assertEqual(self.get_parameter('report.url'), good)
        change = self.env['myndaris.pdf.change'].with_user(self.admin).search([])
        self.assertEqual((change.key, change.old_value, change.new_value), ('report.url', '', good))
        change.action_undo()
        self.assertEqual(self.get_parameter('report.url'), '')
        self.assertEqual(change.state, 'undone')

    def test_undo_respects_newer_changes(self):
        Change = self.env['myndaris.pdf.change'].with_user(self.admin)
        change = Change._make("Test", 'report.url', 'http://127.0.0.1:1', self.env.company)
        self.assertFalse(Change._make("Again", 'report.url', 'http://127.0.0.1:1', self.env.company))
        self.set_parameter('report.url', 'http://127.0.0.1:2')
        with self.assertRaises(UserError):
            change.action_undo()
        self.assertEqual(self.get_parameter('report.url'), 'http://127.0.0.1:2')

    def test_other_addresses_are_of_this_server(self):
        run = checks.PdfChecks(self.env['myndaris.pdf.checkup'])
        run.address = f"http://localhost:{checks.config['http_port']}/"
        addresses = run.get_other_addresses()
        self.assertTrue(addresses)
        self.assertNotIn(run.address.rstrip('/'), addresses)
        for address in addresses:
            self.assertTrue(address.startswith('http://') and address.endswith(f":{checks.config['http_port']}"))
        self.set_parameter('report.url', 'http://odoo:8069')
        self.assertEqual(run.get_other_addresses()[0], 'https://erp.example.com')

    def test_the_test_pdf_decides(self):
        """If the engine prints well through an address that this test cannot open, there is no problem."""
        checkup = self.run_checkup(answers={'https://erp.example.com': lambda path: Answer('certificate')})
        self.assertEqual(self.get_line(checkup, 'address').state, 'ok')

    def test_background_emails_with_several_databases(self):
        with patch.object(checks.PdfChecks, 'test_address', lambda *args: ('databases', '')):
            checkup = self.run_checkup()
        self.assertEqual(self.get_line(checkup, 'databases').state, 'warning')
        self.assertEqual(self.get_line(checkup, 'address').state, 'ok')

    def test_unreachable_address_without_solution(self):
        checkup = self.run_checkup(answers={}, printed={'': make_pdf(styles=False)})
        line = self.get_line(checkup, 'address')
        self.assertEqual(line.state, 'error')
        self.assertFalse(line.fix_code)
        self.assertIn('report.url', line.steps)

    def test_address_that_does_not_answer(self):
        """The test PDF would keep the server busy for minutes: it is not printed."""
        checkup = self.run_checkup(answers={'https://erp.example.com': lambda path: Answer('timeout')}, printed={})
        self.assertEqual(self.get_line(checkup, 'sample').state, 'warning')
        self.assertEqual(checkup.state, 'error')
        self.assertFalse(checkup.sample_pdf)

    def test_missing_style_files(self):
        checkup = self.run_checkup(
            answers={'https://erp.example.com': lambda path: IMAGE if path == checks.TEST_IMAGE else Answer('status', '500')},
            printed={'': make_pdf(styles=False)})
        self.assertEqual(self.get_line(checkup, 'styles').fix_code, 'assets')
        bundle = self.env['ir.attachment'].sudo().create({
            'name': "bundle", 'url': '/web/assets/1/test.css', 'public': True, 'res_model': 'ir.ui.view', 'res_id': 0, 'raw': b'a{}',
        })
        self.apply_fix(checkup, 'styles')
        self.assertFalse(bundle.exists())

    def test_mistake_in_the_styles(self):
        broken = Answer('ok', content=b'a{} /* ## CSS error message ##*/ body::before{}')
        checkup = self.run_checkup(
            answers={'https://erp.example.com': lambda path: IMAGE if path == checks.TEST_IMAGE else broken},
            printed={'': make_pdf(styles=False)})
        self.assertIn("mistake", self.get_line(checkup, 'styles').name)

    def test_engine_problems(self):
        for state, engine, title in (
            ('install', None, "not installed"),
            ('install', Engine('wkhtmltopdf', '0.12.6'), "Restart Odoo"),
            ('broken', None, "does not work"),
            ('workers', Engine('wkhtmltopdf', '0.12.6'), "single worker"),
        ):
            checkup = self.run_checkup(engine_state=state, engine=engine)
            self.assertIn(title, self.get_line(checkup, 'engine').name)
            self.assertEqual(checkup.headline, "Your PDFs cannot be printed")
            self.assertFalse(self.get_line(checkup, 'sample'))
        incomplete = self.run_checkup(engine=Engine('wkhtmltopdf', '0.12.6', is_complete=False))
        self.assertEqual(self.get_line(incomplete, 'engine').state, 'error')
        old = self.run_checkup(engine=Engine('wkhtmltopdf', '0.12.5'))
        self.assertEqual(self.get_line(old, 'engine').state, 'warning')

    def test_a_single_worker_cannot_answer(self):
        """It is busy with the checkup itself: the address must not be blamed."""
        checkup = self.run_checkup(
            answers={'https://erp.example.com': lambda path: Answer('timeout')}, printed={}, engine_state='workers')
        self.assertEqual(self.get_line(checkup, 'engine').state, 'error')
        self.assertFalse(self.get_line(checkup, 'address') or self.get_line(checkup, 'sample'))
        self.assertIn("Answer of the address: not tested", checkup.summary)

    def test_paper_muncher(self):
        """The other engine of Odoo does not use the address, and its PDF files do not say if they have styles."""
        engine = Engine('paper-muncher', '0.6')
        with patch.object(checks.PdfChecks, 'get_engine_name', lambda checks_self: 'paper-muncher'):
            checkup = self.run_checkup(answers={'https://erp.example.com': lambda path: Answer('timeout')}, engine=engine)
        self.assertEqual(self.get_line(checkup, 'engine').state, 'ok')
        self.assertEqual(self.get_line(checkup, 'sample').state, 'info')
        self.assertFalse(self.get_line(checkup, 'address') or self.get_line(checkup, 'images') or self.get_line(checkup, 'font'))
        self.assertIn("styles not tested", checkup.summary)
        self.assertNotEqual(checkup.state, 'error')

    def test_engine_error_in_any_language(self):
        for message, code in (
            ("Wkhtmltopdf failed (error code: -11). Memory limit too low. Message : ", 'error code: -11'),
            ("Ocurrió un error con Wkhtmltopdf (código de error: -11). El límite de memoria es demasiado bajo", 'error code: -11'),
            ("Échec de wkhtmltopdf (code d’erreur : -6). Message : (1)", 'error code: -6'),
            ("Wkhtmltopdf 失败（错误代码：-11）。消息：", 'error code: -11'),
            ("wkhtmltopdf: Warning: http://10.0.0.1/a (404)", ''),
        ):
            self.assertEqual(get_engine_error([message]), code)
        checkup = self.run_checkup(printed={'': UserError("Errore Wkhtmltopdf (codice: -11). Limite di memoria troppo basso")})
        self.assertIn('limit_memory_hard', self.get_line(checkup, 'sample').steps)

    def test_sample_problems(self):
        checkup = self.run_checkup(printed={'': UserError("Wkhtmltopdf failed (error code: -11). Memory limit too low")})
        self.assertIn('limit_memory_hard', self.get_line(checkup, 'sample').steps)
        self.assertEqual(checkup.headline, "Your PDFs cannot be printed")
        checkup = self.run_checkup(printed={'': make_pdf(text='', image=False)})
        self.assertEqual(checkup.headline, "Your PDFs come out blank")
        checkup = self.run_checkup(printed={'': make_pdf(image=False)})
        self.assertEqual(self.get_line(checkup, 'images').state, 'error')

    def test_font(self):
        run = checks.PdfChecks(self.env['myndaris.pdf.checkup'])
        self.env.company.font = 'Open_Sans'
        content = PdfContent(1, 1, 210, 297, 5, frozenset(['OpenSans-Regular']), frozenset(), False)
        run.explain_font(content)
        run.explain_font(content._replace(fonts=frozenset(['DejaVuSerif'])))
        self.assertEqual([result['state'] for result in run.results], ['ok', 'warning'])

    def test_paper(self):
        company = self.env.company
        company.country_id = self.env.ref('base.us')
        company.paperformat_id = self.env.ref('base.paperformat_euro')
        checkup = self.run_checkup()
        self.assertEqual(self.get_line(checkup, 'paper').state, 'info')
        self.apply_fix(checkup, 'paper')
        self.assertEqual(company.paperformat_id, self.env.ref('base.paperformat_us'))
        self.env['myndaris.pdf.change'].with_user(self.admin).search([]).action_undo()
        self.assertEqual(company.paperformat_id, self.env.ref('base.paperformat_euro'))
        company.paperformat_id = False
        self.assertEqual(self.get_line(self.run_checkup(), 'paper').state, 'error')

    def test_changing_address_and_print_delay(self):
        self.set_parameter('report.print_delay', '9000')
        checkup = self.run_checkup()
        self.apply_fix(checkup, 'freeze')
        self.assertTrue(self.get_parameter('web.base.url.freeze'))
        self.apply_fix(checkup, 'delay')
        self.assertFalse(self.get_parameter('report.print_delay'))
        checkup = self.run_checkup()
        self.assertFalse(self.get_line(checkup, 'freeze') or self.get_line(checkup, 'delay'))

    def test_own_document(self):
        report = self.env['ir.actions.report'].create({
            'name': "Card", 'model': 'res.partner', 'report_type': 'qweb-pdf', 'report_name': 'myndaris_pdf_checkup.test_card',
        })
        checkup = self.run_checkup(report=report, printed={'': make_pdf(), report.report_name: make_pdf()})
        self.assertEqual(self.get_line(checkup, 'document').state, 'ok')
        checkup = self.run_checkup(report=report, printed={'': make_pdf(), report.report_name: ValueError("Private text")})
        line = self.get_line(checkup, 'document')
        self.assertEqual((line.state, line.detail), ('error', "Private text"))
        self.assertNotIn("Private text", checkup.summary)
        # Printed through the address that works: it is not what the customers receive yet
        good = 'http://127.0.0.1:8069'
        checkup = self.run_checkup(
            report=report, answers={good: self.answer_well}, printed={'': make_pdf(styles=False), good: make_pdf()}, others=[good])
        line = self.get_line(checkup, 'document')
        self.assertEqual((line.state, line.name), ('ok', '"Card" comes out right with the solution'))
        report.domain = "[('id', '=', 0)]"
        self.assertEqual(self.get_line(self.run_checkup(report=report), 'document').state, 'info', "The filter of the report counts")
        report.domain = False
        report.model = 'myndaris.pdf.fix'
        self.assertEqual(self.get_line(self.run_checkup(report=report), 'document').state, 'info')

    def test_document_that_the_administrator_cannot_read(self):
        """As an administrator without rights in Invoicing: the page opens, and the rest is checked."""
        forbidden = next(
            name for name, Model in self.env.items()
            if not Model._abstract and not Model._transient and not Model.with_user(self.admin).has_access('read'))
        report = self.env['ir.actions.report'].create({
            'name': "Secret", 'model': forbidden, 'report_type': 'qweb-pdf', 'report_name': 'myndaris_pdf_checkup.test_secret',
        })
        self.env['ir.model.data'].create({
            'module': 'myndaris_pdf_checkup', 'name': 'test_secret_report', 'model': 'ir.actions.report', 'res_id': report.id,
        })
        with patch.object(pdf_checkup, 'USUAL_REPORTS', ('myndaris_pdf_checkup.test_secret_report',)):
            action = self.env['myndaris.pdf.checkup'].with_user(self.admin).action_open()
        self.assertFalse(self.env['myndaris.pdf.checkup'].browse(action['res_id']).report_id)
        line = self.get_line(self.run_checkup(report=report), 'document')
        self.assertEqual(line.state, 'info')
        self.assertIn("permission", line.name)
        # The same if the rights are missing in something that the document contains
        report.model = 'res.partner'
        checkup = self.run_checkup(report=report, printed={'': make_pdf(), report.report_name: AccessError("Not allowed")})
        self.assertIn("permission", self.get_line(checkup, 'document').name)

    def test_test_page(self):
        checkup = self.env['myndaris.pdf.checkup'].create({'company_id': self.env.company.id})
        html = self.env['ir.actions.report']._render_qweb_html(checks.SAMPLE_REPORT, checkup.ids)[0].decode()
        self.assertIn(checks.TEST_IMAGE, html)
        self.assertIn("Test document", html)

    def test_menu_and_access(self):
        Checkup = self.env['myndaris.pdf.checkup']
        action = Checkup.with_user(self.admin).action_open()
        self.assertEqual(Checkup.with_user(self.admin).action_open()['res_id'], action['res_id'])
        checkup = Checkup.browse(action['res_id'])
        for model in ('checkup', 'checkup.line', 'change', 'incident', 'fix'):
            with self.assertRaises(AccessError):
                self.env[f'myndaris.pdf.{model}'].with_user(self.employee).search([])
        with self.assertRaises(AccessError):
            Checkup.with_user(self.employee).action_open()
        with self.assertRaises(AccessError):
            checkup.with_user(self.employee).action_protection_stop()
