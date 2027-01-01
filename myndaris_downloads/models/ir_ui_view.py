from odoo import models


class IrUiView(models.Model):
    _inherit = 'ir.ui.view'

    def _default_website_meta(self):
        """ Give the page /downloads a description for the search engines and the social networks. It can be changed in
        the SEO options of the page, as in any other one. """
        res = super()._default_website_meta()
        if self.key == 'myndaris_downloads.downloads':
            description = self.env._("Manuals, catalogs and all the documents that you need.")
            res['default_meta_description'] = description
            res['default_opengraph']['og:description'] = description
            res['default_twitter']['twitter:description'] = description
        return res
