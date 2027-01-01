from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    myndaris_glossary_link_pages = fields.Boolean(related='website_id.myndaris_glossary_link_pages', readonly=False)
    myndaris_glossary_link_posts = fields.Boolean(related='website_id.myndaris_glossary_link_posts', readonly=False)
    myndaris_glossary_link_products = fields.Boolean(related='website_id.myndaris_glossary_link_products', readonly=False)
    myndaris_glossary_link_terms = fields.Boolean(related='website_id.myndaris_glossary_link_terms', readonly=False)
    myndaris_glossary_excluded_page_ids = fields.Many2many(
        related='website_id.myndaris_glossary_excluded_page_ids', readonly=False,
        domain="[('website_id', 'in', (False, website_id))]")
    myndaris_glossary_max_links = fields.Integer(related='website_id.myndaris_glossary_max_links', readonly=False)
    myndaris_glossary_tooltip = fields.Boolean(related='website_id.myndaris_glossary_tooltip', readonly=False)
    myndaris_glossary_credit = fields.Boolean(related='website_id.myndaris_glossary_credit', readonly=False)
    # To show only the settings of the apps that are installed
    myndaris_glossary_has_blog = fields.Boolean(default=lambda self: 'blog.post' in self.env)
    myndaris_glossary_has_shop = fields.Boolean(
        default=lambda self: 'website_description' in self.env.get('product.template', self)._fields)
