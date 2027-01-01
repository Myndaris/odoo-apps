from ast import literal_eval

from markupsafe import Markup

from odoo import Command, api, fields, models
from odoo.tools import BinaryBytes

from ..tools.checks import PdfChecks

RESULT_STATES = [
    ('error', "Problem"),
    ('warning', "To improve"),
    ('info', "Advice"),
    ('ok', "Right"),
]
# Documents offered as a test, if the app is installed
USUAL_REPORTS = (
    'account.account_invoices',
    'sale.action_report_saleorder',
    'purchase.action_report_purchase_order',
    'stock.action_report_delivery',
)


class PdfCheckup(models.Model):
    _name = 'myndaris.pdf.checkup'
    _description = "PDF Checkup"

    company_id = fields.Many2one('res.company', string="Company", required=True, readonly=True, ondelete='cascade')
    state = fields.Selection([
        ('new', "Not checked"),
        ('error', "With problems"),
        ('warning', "To improve"),
        ('ok', "Right"),
    ], string="Result", required=True, default='new', readonly=True)
    headline = fields.Char(readonly=True)
    check_date = fields.Datetime(string="Last Check", readonly=True)
    line_ids = fields.One2many('myndaris.pdf.checkup.line', 'checkup_id', string="Results", readonly=True)
    problem_ids = fields.One2many('myndaris.pdf.checkup.line', 'checkup_id', string="To Fix", domain=[('state', '!=', 'ok')], readonly=True)
    right_ids = fields.One2many('myndaris.pdf.checkup.line', 'checkup_id', string="Checked and Right", domain=[('state', '=', 'ok')], readonly=True)
    report_id = fields.Many2one(
        'ir.actions.report', string="Document to Test", ondelete='set null',
        domain="[('report_type', '=like', 'qweb-pdf%'), ('binding_model_id', '!=', False)]",
        help="The last document of this type is printed as a test. Nothing is saved or sent.",
    )
    sample_pdf = fields.Binary(string="Test PDF", readonly=True)
    fixed_pdf = fields.Binary(string="Test PDF with the Solution", readonly=True)
    figure_time = fields.Char(string="Time to Print", readonly=True)
    figure_size = fields.Char(string="Size of the Test PDF", readonly=True)
    figure_engine = fields.Char(string="PDF Engine", readonly=True)
    summary = fields.Text(string="Technical Summary", readonly=True)
    protection = fields.Selection([
        ('off', "Off"),
        ('warn', "Warn"),
        ('stop', "Stop the email"),
    ], string="Protection", compute='_compute_protection')
    incident_count = fields.Integer(compute='_compute_counts')
    change_count = fields.Integer(compute='_compute_counts')

    @api.depends('company_id')
    def _compute_display_name(self):
        for checkup in self:
            checkup.display_name = self.env._("Check my PDFs")

    def _compute_protection(self):
        self.protection = self.env['myndaris.pdf.incident']._get_protection()

    def _compute_counts(self):
        self.incident_count = self.env['myndaris.pdf.incident'].search_count([])
        self.change_count = self.env['myndaris.pdf.change'].search_count([])

    # ------------------------------------------------------------------
    # Checkup
    # ------------------------------------------------------------------

    @api.model
    def action_open(self):
        company = self.env.company
        checkup = self.search([('company_id', '=', company.id)], limit=1) or self.create({
            'company_id': company.id,
            'report_id': self._get_usual_report().id,
        })
        return checkup._get_action()

    def _get_action(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._("Check my PDFs"),
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'main',
        }

    @api.model
    def _get_usual_report(self):
        for xmlid in USUAL_REPORTS:
            report = self.env.ref(xmlid, raise_if_not_found=False)
            if report and self._get_last_document(report):
                return report
        return self.env['ir.actions.report']

    @api.model
    def _get_last_document(self, report):
        Model = self.env.get(report.model)
        if Model is None or Model._abstract or Model._transient or not Model.has_access('read'):
            return self.env['base'].browse()
        domain = literal_eval(report.domain or '[]')
        if 'company_id' in Model._fields:
            domain.append(('company_id', 'in', [self.env.company.id, False]))
        if report.model == 'account.move':
            domain += [('move_type', 'in', ['out_invoice', 'out_refund']), ('state', '=', 'posted')]
        return Model.search(domain, order='id desc', limit=1)

    def action_run(self):
        self.ensure_one()
        checkup = self.with_company(self.company_id)
        checks = PdfChecks(checkup)
        results = checks.run()
        states = {result['state'] for result in results}
        sample, fixed = checks.sample, checks.fixed_sample
        printed = next((test for test in (sample, fixed) if test and test.pdf), None)
        checkup.write({
            'state': next((state for state in ('error', 'warning') if state in states), 'ok'),
            'headline': checkup._get_headline(checks, states),
            'check_date': fields.Datetime.now(),
            'line_ids': [Command.clear()] + [
                Command.create({**result, 'sequence': sequence, 'steps': self._format_steps(result['steps'])})
                for sequence, result in enumerate(results)
            ],
            'sample_pdf': self._encode_file(sample and sample.pdf and sample.content),
            'fixed_pdf': self._encode_file(fixed and fixed.content),
            'figure_time': self.env._("%s s", f'{printed.seconds:.1f}') if printed else False,
            'figure_size': self.env._("%s KB", max(1, round(printed.pdf.size / 1024))) if printed else False,
            'figure_engine': checks.engine_version,
            'summary': checks.get_summary(),
        })
        return True

    @api.model
    def _encode_file(self, content):
        return BinaryBytes(content) if content else False

    @api.model
    def _format_steps(self, steps):
        if not steps:
            return False
        tag = Markup('ol') if len(steps) > 1 else Markup('ul')
        items = Markup().join(Markup('<li>%s</li>') % step for step in steps)
        return Markup('<%s>%s</%s>') % (tag, items, tag)

    def _get_headline(self, checks, states):
        sample = checks.sample
        if 'error' in states:
            if not checks.engine_ready or (sample and sample.error):
                return self.env._("Your PDFs cannot be printed")
            if sample and sample.pdf.is_blank:
                return self.env._("Your PDFs come out blank")
            if not sample or sample.pdf.without_styles:
                return self.env._("Your PDFs come out without design")
            return self.env._("There is a problem with your PDFs")
        if 'warning' in states:
            return self.env._("Your PDFs work, but they can be better")
        if not checks.styles_tested:
            return self.env._("Your PDFs are created")
        return self.env._("Your PDFs come out right")

    # ------------------------------------------------------------------
    # Protection and related documents
    # ------------------------------------------------------------------

    def action_protection_off(self):
        return self._set_protection('off')

    def action_protection_warn(self):
        return self._set_protection('warn')

    def action_protection_stop(self):
        return self._set_protection('stop')

    def _set_protection(self, protection):
        self.check_access('write')
        self.env['myndaris.pdf.incident']._set_protection(protection)
        return True

    def action_open_incidents(self):
        return self.env['ir.actions.act_window']._for_xml_id('myndaris_pdf_checkup.action_pdf_incident')

    def action_open_changes(self):
        return self.env['ir.actions.act_window']._for_xml_id('myndaris_pdf_checkup.action_pdf_change')


class PdfCheckupLine(models.Model):
    _name = 'myndaris.pdf.checkup.line'
    _description = "Result of the PDF Checkup"
    _order = 'sequence, id'

    checkup_id = fields.Many2one('myndaris.pdf.checkup', required=True, readonly=True, index=True, ondelete='cascade')
    sequence = fields.Integer(readonly=True)
    code = fields.Char(required=True, readonly=True)
    state = fields.Selection(RESULT_STATES, string="Result", required=True, readonly=True)
    name = fields.Char(string="Check", required=True, readonly=True)
    message = fields.Text(string="Explanation", readonly=True)
    steps = fields.Html(string="How to Fix It", readonly=True)
    detail = fields.Text(string="Technical Detail", readonly=True)
    fix_code = fields.Selection([
        ('report_url', "Print through the address that works"),
        ('freeze', "Keep the address fixed"),
        ('assets', "Rebuild the style files"),
        ('print_delay', "Use the usual wait"),
        ('paper', "Choose the usual paper"),
        ('layout', "Open the document layout"),
    ], string="Solution", readonly=True)
    fix_value = fields.Char(readonly=True)

    def action_fix(self):
        """Nothing is changed here: a window explains the change and asks for confirmation."""
        self.ensure_one()
        if self.fix_code == 'layout':
            return self.env['ir.actions.act_window']._for_xml_id('web.action_base_document_layout_configurator')
        return {
            'type': 'ir.actions.act_window',
            'name': dict(self._fields['fix_code']._description_selection(self.env))[self.fix_code],
            'res_model': 'myndaris.pdf.fix',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': {'default_line_id': self.id},
        }
