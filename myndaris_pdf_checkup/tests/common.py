import io
from unittest.mock import patch

from PIL import Image
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from odoo.tests import TransactionCase, new_test_user

from odoo.addons.myndaris_pdf_checkup.tools import checks
from odoo.addons.myndaris_pdf_checkup.tools.address import Answer
from odoo.addons.myndaris_pdf_checkup.tools.engine import Engine
from odoo.addons.myndaris_pdf_checkup.tools.pdf_content import MARKER_CLASS, MARKER_URL

STYLES = Answer('ok', content=f'.{MARKER_CLASS}{{display:none}}'.encode())
IMAGE = Answer('ok', content=b'\x89PNG')


def make_pdf(text="Invoice", styles=True, image=True):
    """A4 page like the ones that the PDF engine creates."""
    stream = io.BytesIO()
    page = canvas.Canvas(stream, pagesize=(210 * mm, 297 * mm))
    if text:
        page.drawString(50, 700, text)
    if image:
        page.drawImage(ImageReader(Image.new('RGB', checks.TEST_IMAGE_SIZE, 'green')), 50, 500)
    if not styles:
        page.linkURL(MARKER_URL, (0, 0, 5, 5))
    page.showPage()
    page.save()
    return stream.getvalue()


class PdfCheckupCase(TransactionCase):
    _test_user_groups = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.parameters = cls.env['ir.config_parameter'].sudo()
        cls.set_parameter('web.base.url', 'https://erp.example.com')
        cls.set_parameter('web.base.url.freeze', '')
        cls.set_parameter('report.url', '')
        cls.admin = new_test_user(cls.env, 'pdf_admin', 'base.group_system')
        cls.employee = new_test_user(cls.env, 'pdf_employee', 'base.group_user')
        cls.Incident = cls.env['myndaris.pdf.incident']
        cls.partner = cls.env['res.partner'].create({'name': "Customer", 'email': "customer@example.com"})

    @classmethod
    def set_parameter(cls, key, value):
        cls.parameters.set_str(key, value or None)

    @classmethod
    def get_parameter(cls, key):
        return cls.parameters.get_str(key)

    def run_checkup(self, answers=None, printed=None, engine_state='ok', engine=Engine('wkhtmltopdf', '0.12.6.1'), report=False, others=()):
        """Run the checkup with a pretended server.

        :param answers: address -> function(path) that returns its Answer. The rest do not exist
        :param printed: address ('' for the current one) -> content of the test PDF, or an exception
        :param others: other addresses of the server
        """
        answers = answers if answers is not None else {'https://erp.example.com': self.answer_well}
        printed = printed if printed is not None else {'': make_pdf()}

        def ask(address, path):
            return answers[address](path) if address in answers else Answer('unknown')

        def print_pdf(checks_self, report_ref, record, address=''):
            content = printed[address if (address or report_ref == checks.SAMPLE_REPORT) else report_ref]
            if isinstance(content, Exception):
                return checks.Printed(error=str(content), error_type=type(content).__name__, seconds=1)
            return checks.Printed(content, seconds=2)

        checkup = self.env['myndaris.pdf.checkup'].with_user(self.admin).create({
            'company_id': self.env.company.id,
            'report_id': report and report.id,
        })
        with (
            patch.object(checks, 'ask', ask),
            patch.object(checks, 'db_list', lambda force, host: [self.env.cr.dbname]),
            patch.object(checks, 'find_engine', lambda name: engine),
            patch.object(checks.PdfChecks, 'get_engine_state', lambda checks_self, name: engine_state),
            patch.object(checks.PdfChecks, 'get_other_addresses', lambda checks_self: others),
            patch.object(checks.PdfChecks, 'print_pdf', print_pdf),
        ):
            checkup.action_run()
        return checkup

    @staticmethod
    def answer_well(path):
        return IMAGE if path == checks.TEST_IMAGE else STYLES

    def get_line(self, checkup, code):
        return checkup.line_ids.filtered(lambda line: line.code == code)
