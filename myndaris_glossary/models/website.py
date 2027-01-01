from markupsafe import Markup

from odoo import api, fields, models, tools
from odoo.http import request

from ..linker import TermLinker, build_index
from ..text_tools import get_sort_key, normalize

# Pages with automatic links: the setting that allows them, and the class of the element with their text
LINKED_MODELS = {
    'website.page': ('myndaris_glossary_link_pages', None),
    'blog.post': ('myndaris_glossary_link_posts', 'o_wblog_post_content_field'),
    'product.template': ('myndaris_glossary_link_products', 'oe_structure'),
    'myndaris.glossary.term': ('myndaris_glossary_link_terms', 'o_myndaris_glossary_text'),
}


class Website(models.Model):
    _inherit = 'website'

    myndaris_glossary_link_pages = fields.Boolean(string="Link glossary terms in website pages", default=True)
    myndaris_glossary_link_posts = fields.Boolean(string="Link glossary terms in blog posts", default=True)
    myndaris_glossary_link_products = fields.Boolean(string="Link glossary terms in product descriptions", default=True)
    myndaris_glossary_link_terms = fields.Boolean(string="Link glossary terms in the glossary itself", default=True)
    myndaris_glossary_excluded_page_ids = fields.Many2many(
        'website.page', 'myndaris_glossary_excluded_page_rel', 'website_id', 'page_id',
        string="Pages without glossary links")
    myndaris_glossary_max_links = fields.Integer(string="Maximum glossary links in a page", default=15)
    myndaris_glossary_tooltip = fields.Boolean(string="Show the definition when pointing at a glossary link", default=True)
    myndaris_glossary_credit = fields.Boolean(string="Show a small 'Powered by Myndaris' link under the glossary")

    _sql_constraints = [
        ('myndaris_glossary_max_links_not_negative', 'CHECK(myndaris_glossary_max_links >= 0)',
         "The maximum number of glossary links cannot be negative."),
    ]

    def _get_myndaris_glossary_domain(self):
        """ Return the domain of the terms that the visitors of this website can see. """
        self.ensure_one()
        return [('is_published', '=', True), ('website_id', 'in', (False, self.id))]

    @tools.ormcache('self.id', 'self.env.lang')
    def _get_myndaris_glossary(self):
        """ Return the terms that visitors see, in alphabetical order, in the current language. """
        return self._read_myndaris_glossary(self._get_myndaris_glossary_domain())

    def _read_myndaris_glossary(self, domain):
        # sudo: the rules of the visitors are in the domain.
        terms = self.env['myndaris.glossary.term'].sudo().search(domain)
        return sorted((term._get_entry() for term in terms), key=lambda entry: get_sort_key(entry['name']))

    @tools.ormcache('self.id', 'self.env.lang')
    def _get_myndaris_glossary_index(self):
        """ Return the published terms by their identifier, and the index to find them in a text. """
        entries = [entry for entry in self._get_myndaris_glossary() if entry['auto_link']]
        names = [(entry['names'][0], entry['id']) for entry in entries]
        synonyms = [(name, entry['id']) for entry in entries for name in entry['names'][1:]]
        return {entry['id']: entry for entry in entries}, build_index(names + synonyms)

    def _search_myndaris_glossary(self, entries, search):
        """ Return the terms with all the words of the search: first those whose name starts with it. """
        search = normalize(search)
        words = search.split()
        found = []
        for entry in entries:
            names = ' '.join(entry['search_names'])
            if not all(word in names or word in entry['search_definition'] for word in words):
                continue
            rank = (
                0 if entry['search_names'][0].startswith(search)
                else 1 if any(name.startswith(search) for name in entry['search_names'])
                else 2 if all(word in names for word in words)
                else 3)
            found.append((rank, entry))
        found.sort(key=lambda result: result[0])
        return [entry for _rank, entry in found]

    def _add_myndaris_glossary_links(self, response, record):
        """ Link the terms of the glossary in a page that is about to be sent to a visitor.

        Editors receive the page without the links: the website editor saves what it finds in the page, and the
        links must never be part of the content.
        """
        self.ensure_one()
        setting, class_name = LINKED_MODELS.get(getattr(record, '_name', None), (None, None))
        if (
            not setting or not self[setting]
            or request.httprequest.method != 'GET' or response.status_code != 200 or response.mimetype != 'text/html'
            or self.env.user.has_group('website.group_website_restricted_editor')
        ):
            return
        # sudo: a visitor cannot read the list of pages.
        if record._name == 'website.page' and record.url in self.sudo().myndaris_glossary_excluded_page_ids.mapped('url'):
            return
        entries, index = self._get_myndaris_glossary_index()
        if not index:
            return
        linker = TermLinker(
            index,
            lambda key, text: self._get_myndaris_glossary_link(entries[key], text),
            linked=record.ids if record._name == 'myndaris.glossary.term' else (),
            limit=self.myndaris_glossary_max_links,
        )
        page = response.get_data(as_text=True)
        if 'o_myndaris_glossary_link' not in page:  # The cache of Odoo may have kept a page with its links.
            response.response = [linker.link_page(page, class_name)]

    def _get_myndaris_glossary_link(self, entry, text):
        title = Markup(' title="%s"') % entry['definition'] if self.myndaris_glossary_tooltip else ''
        url = self.env['ir.http']._url_for(entry['url'])
        return Markup('<a class="o_myndaris_glossary_link" href="%s"%s>%s</a>') % (url, title, text)

    @api.model
    def _search_get_details(self, search_type, order, options):
        result = super()._search_get_details(search_type, order, options)
        if search_type in ('myndaris_glossary', 'all'):
            result.append(self.env['myndaris.glossary.term']._search_get_detail(self, order, options))
        return result
