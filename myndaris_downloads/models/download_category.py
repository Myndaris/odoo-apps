from odoo import api, fields, models


class DownloadCategory(models.Model):
    _name = 'myndaris.download.category'
    _description = "Download Category"
    _inherit = ['website.seo.metadata', 'website.multi.mixin']
    _order = 'sequence, name, id'

    name = fields.Char(required=True, translate=True)
    active = fields.Boolean(default=True)
    sequence = fields.Integer(default=10)
    description = fields.Text(translate=True, help="One or two sentences that visitors and search engines see.")
    document_ids = fields.One2many('myndaris.download', 'category_id', string="Documents")
    document_count = fields.Integer(string="Number of Documents", compute='_compute_document_count')

    @api.depends('document_ids')
    def _compute_document_count(self):
        counts = dict(self.env['myndaris.download']._read_group(
            [('category_id', 'in', self.ids)], ['category_id'], ['__count']))
        for category in self:
            category.document_count = counts.get(category, 0)

    def action_view_documents(self):
        self.ensure_one()
        return {
            **self.env['ir.actions.act_window']._for_xml_id('myndaris_downloads.download_action'),
            'name': self.name,
            'display_name': self.name,
            'domain': [('category_id', '=', self.id)],
            'context': {'default_category_id': self.id},
        }

    def _get_public(self, website):
        """ Return the ones that this website shows, in their order and without the archived ones. """
        return self.search([('id', 'in', self.ids), ('website_id', 'in', (False, website.id))])

    def _get_public_path(self, website):
        """ Return the address of the page of the category. """
        self.ensure_one()
        name = self.with_context(lang=website.default_lang_id.code).name
        return f"/downloads/category/{self.env['ir.http']._slug((self.id, name))}"

    def _default_website_meta(self):
        res = super()._default_website_meta()
        if self.description:
            res['default_opengraph']['og:description'] = self.description
            res['default_twitter']['twitter:description'] = self.description
            res['default_meta_description'] = self.description
        return res
