from odoo import api, models
from odoo.http import request

from ..tools.address import TestedAddress
from ..tools.pdf_content import add_marker, is_without_styles


class IrActionsReport(models.Model):
    _inherit = 'ir.actions.report'

    def _get_report_url(self, layout=None):
        tested = self.env.context.get('myndaris_pdf_address')
        return tested if isinstance(tested, TestedAddress) else super()._get_report_url(layout=layout)

    @api.model
    def _run_pdf_engine_without_processing(self, engine_name, bodies, *args, **kwargs):
        if engine_name == 'wkhtmltopdf' and self._myndaris_adds_marker():
            bodies = [add_marker(body) for body in bodies]
        return super()._run_pdf_engine_without_processing(engine_name, bodies, *args, **kwargs)

    def _pre_render_qweb_pdf(self, report_ref, res_ids=None, data=None):
        documents, report_type = super()._pre_render_qweb_pdf(report_ref, res_ids=res_ids, data=data)
        if report_type == 'pdf' and not self.env.context.get('myndaris_pdf_checkup'):
            self._myndaris_look_for_faulty(report_ref, res_ids, documents)
        return documents, report_type

    @api.model
    def _myndaris_adds_marker(self):
        return self.env.context.get('myndaris_pdf_checkup') or self.env['myndaris.pdf.incident']._get_protection() != 'off'

    def _myndaris_look_for_faulty(self, report_ref, res_ids, documents):
        """Write down the documents printed without design, and tell the person who is printing them."""
        Incident = self.env['myndaris.pdf.incident']
        if Incident._get_protection() == 'off':
            return
        faulty_ids = [
            res_id for res_id, document in documents.items()
            if document['stream'] and is_without_styles(document['stream'].getvalue())
        ]
        if not faulty_ids:
            return
        if False in faulty_ids:  # Odoo could not split the file: it has all the documents
            faulty_ids = [res_ids] if isinstance(res_ids, int) else res_ids or []
        report = self._get_report(report_ref)
        incidents = Incident._log(report.model, faulty_ids, report=report)
        if request and self.env.user._is_internal():
            incidents._notify_user()
