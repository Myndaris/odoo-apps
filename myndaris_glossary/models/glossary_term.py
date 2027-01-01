from odoo import api, fields, models
from odoo.tools.translate import html_translate

from ..text_tools import get_letter, normalize, split_list


class GlossaryTerm(models.Model):
    _name = 'myndaris.glossary.term'
    _description = "Glossary Term"
    _inherit = ['website.seo.metadata', 'website.published.multi.mixin', 'website.searchable.mixin']
    _order = 'name, id'

    name = fields.Char(string="Term", required=True, translate=True)
    active = fields.Boolean(default=True)
    definition = fields.Text(
        string="Short Definition", required=True, translate=True,
        help="One or two sentences. Visitors see it in the index, at the top of the page of the term and when they "
             "point at the term in your pages. Search engines show it too.")
    synonyms = fields.Char(
        translate=True, help="Other ways to write or to call it, separated by commas: plurals, acronyms, other names. "
                             "They are also found by the search and linked in your pages.")
    description = fields.Html(
        string="Full Text", translate=html_translate, sanitize_overridable=True, sanitize_attributes=False,
        sanitize_form=False, help="Explanation, examples or pictures. It is shown under the short definition.")
    category_ids = fields.Many2many(
        'myndaris.glossary.category', 'myndaris_glossary_term_category_rel', 'term_id', 'category_id', string="Categories")
    related_ids = fields.Many2many(
        'myndaris.glossary.term', 'myndaris_glossary_term_related_rel', 'term_id', 'related_id', string="Related Terms",
        domain="[('id', '!=', id)]", help="Each of the two terms shows the other one in its page.")
    related_from_ids = fields.Many2many(
        'myndaris.glossary.term', 'myndaris_glossary_term_related_rel', 'related_id', 'term_id', string="Related From")
    auto_link = fields.Boolean(
        string="Link Automatically", default=True,
        help="Link this term the first time it appears in the pages of your website.")
    repeated_names = fields.Char(compute='_compute_repeated_names')

    @api.depends('name', 'synonyms', 'website_id')
    def _compute_repeated_names(self):
        """ Name the texts that are also in other terms: only one of the terms can be linked. """
        others = self.search_fetch([], ['name', 'synonyms', 'website_id'])
        for term in self:
            names = {normalize(name): name for name in term._get_names()}
            repeated = {
                normalize(name)
                for other in others - term._origin
                if not term.website_id or not other.website_id or other.website_id == term.website_id
                for name in other._get_names()
            }
            term.repeated_names = ', '.join(names[name] for name in names if name in repeated)

    @api.depends('name', 'seo_name')
    def _compute_website_url(self):
        super()._compute_website_url()
        for term in self:
            if term.id:
                term.website_url = '/glossary/%s' % self.env['ir.http']._slug(term)

    @api.model_create_multi
    def create(self, vals_list):
        self.env.registry.clear_cache()
        return super().create(vals_list)

    def write(self, vals):
        self.env.registry.clear_cache()
        if 'active' in vals and not vals['active']:
            vals = {**vals, 'is_published': False}  # Its address must stop working too.
        return super().write(vals)

    def unlink(self):
        self.env.registry.clear_cache()
        return super().unlink()

    def action_publish(self):
        self.write({'is_published': True})

    def action_unpublish(self):
        self.write({'is_published': False})

    def _get_names(self):
        """ Return the name of the term and its synonyms. """
        self.ensure_one()
        return [name for name in (self.name, *split_list(self.synonyms)) if name]

    def _get_entry(self):
        """ Return what the public pages need to list this term and to link it, as plain values that can be cached. """
        self.ensure_one()
        names = self._get_names()
        return {
            'id': self.id,
            'name': self.name,
            'names': names,
            'definition': self.definition,
            'url': self.website_url,
            'letter': get_letter(self.name),
            'category_ids': self.category_ids.ids,
            'auto_link': self.auto_link,
            'is_published': self.is_published,
            'search_names': [normalize(name) for name in names],
            'search_definition': normalize(self.definition),
        }

    def _default_website_meta(self):
        res = super()._default_website_meta()
        opengraph, twitter = res['default_opengraph'], res['default_twitter']
        opengraph['og:type'] = 'article'
        opengraph['og:title'] = twitter['twitter:title'] = self.name
        opengraph['og:description'] = twitter['twitter:description'] = self.definition
        res['default_meta_description'] = self.definition
        return res

    @api.model
    def _search_get_detail(self, website, order, options):
        """ Add the terms to the search of the website. """
        mapping = {
            'name': {'name': 'name', 'type': 'text', 'match': True},
            'website_url': {'name': 'website_url', 'type': 'text', 'truncate': False},
        }
        if options.get('displayDescription', True):
            mapping['description'] = {'name': 'definition', 'type': 'text', 'match': True}
        return {
            'model': self._name,
            'base_domain': [website._get_myndaris_glossary_domain()],
            'search_fields': ['name', 'synonyms', 'definition'],
            'fetch_fields': ['name', 'website_url', 'definition'],
            'mapping': mapping,
            'icon': 'fa-book',
            'order': 'name',
        }
