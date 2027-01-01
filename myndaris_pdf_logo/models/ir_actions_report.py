import re

import lxml.html

from odoo import models
from odoo.tools.image import image_data_uri

from .document_logo import get_extra_space, get_sized_drawing


class IrActionsReport(models.Model):
    _inherit = 'ir.actions.report'

    def _run_pdf_engine(self, engine_name, html, report_ref=False, landscape=False, **kwargs):
        html = self._get_report(report_ref)._myndaris_adapt_to_logo(html)
        return super()._run_pdf_engine(engine_name, html, report_ref=report_ref, landscape=landscape, **kwargs)

    def _myndaris_adapt_to_logo(self, html):
        """Prepare the document for the logo: the size of a drawing and the room that a tall one needs.

        The text moves down with the attributes of the html tag that Odoo reads before the paper format.
        """
        html = html.encode() if isinstance(html, str) else html
        root = lxml.html.fromstring(html, parser=lxml.html.HTMLParser(encoding='utf-8'))
        headers = root.xpath("//div[contains(concat(' ', normalize-space(@class), ' '), ' header ')]/@class")
        company_ids = {int(company_id) for company_id in re.findall(r'o_company_(\d+)_layout', ' '.join(headers))}
        companies = self.env['res.company'].sudo().browse(company_ids).exists()
        for company in companies:
            if drawing := get_sized_drawing(company):
                html = html.replace(image_data_uri(company.logo).encode(), image_data_uri(drawing).encode())

        paperformat = self.get_paperformat()
        extra = max((get_extra_space(company, paperformat) for company in companies), default=0)
        if not extra:
            return html

        def add_margins(match):
            tag = match[0]
            for name, value in (
                (b'data-report-margin-top', paperformat.margin_top),
                (b'data-report-header-spacing', paperformat.header_spacing),
            ):
                if current := re.search(rb'\s%s="([\d.]+)"' % name, tag):
                    value = float(current[1])
                    tag = tag.replace(current[0], b'')
                tag = tag[:-1] + b' %s="%d">' % (name, value + extra)
            return tag

        return re.sub(rb'<html\b[^>]*>', add_margins, html, count=1)
