from odoo import fields, models
from odoo.tools import BinaryBytes

from ..tools.catalog_renderer import CatalogRenderer


class MyndarisProductCatalogPart(models.Model):
    """Some pages of a catalog that is being generated. The parts are deleted when the PDF is ready."""
    _name = 'myndaris.product.catalog.part'
    _description = "Part of a Catalog in Progress"
    _order = 'catalog_id, sequence'

    catalog_id = fields.Many2one('myndaris.product.catalog', string="Catalog", required=True, index=True, ondelete='cascade')
    sequence = fields.Integer()
    pages = fields.Json()
    attempts = fields.Integer()
    done = fields.Boolean()
    pdf = fields.Binary("PDF", attachment=True)

    def _generate(self):
        """Makes the PDF of this part with the rights, company and language of the catalog."""
        self.ensure_one()
        catalog = self.catalog_id._for_printing()
        pdf = catalog._html_to_pdf(CatalogRenderer(catalog).render(self.pages))
        self.write({'pdf': BinaryBytes(pdf), 'done': True})
