from urllib.parse import quote

from odoo import _, http
from odoo.http import request
from odoo.tools.json import scriptsafe as json_scriptsafe
from odoo.tools.translate import LazyTranslate

from ..text_tools import get_alphabet

_lt = LazyTranslate(__name__)

MAX_TERMS_IN_PAGE = 400  # With more, the index shows one letter at a time
MAX_RESULTS = 100
MAX_RELATED = 8


class Glossary(http.Controller):

    def _sitemap_glossary(env, rule, qs):  # noqa: B902 - Odoo calls it without a controller
        website = env['website'].get_current_website()
        # sudo: the rules of the visitors are already in the domain.
        terms = env['myndaris.glossary.term'].sudo().search(website._get_myndaris_glossary_domain())
        slug = env['ir.http']._slug
        pages = [{'loc': '/glossary'}] if terms else []
        pages += [{'loc': f'/glossary/category/{slug(category)}'} for category in terms.category_ids]
        pages += [{'loc': term.website_url, 'lastmod': term.write_date.date()} for term in terms]
        for page in pages:
            if not qs or qs.lower() in page['loc'].lower():
                yield page

    def _is_editor(self):
        """ Designers see what any visitor sees in the websites of the companies where they do not work. """
        return (
            request.env.user.has_group('website.group_website_designer')
            and request.website.company_id in request.env.companies)

    def _get_entries(self, website):
        """ Visitors see the published terms of the website, and its editors also see the others. """
        if self._is_editor():
            return website._read_myndaris_glossary([('website_id', 'in', (False, website.id))])
        return website._get_myndaris_glossary()

    @http.route('/glossary', type='http', auth='public', website=True, readonly=True,
                sitemap=_sitemap_glossary, list_as_website_content=_lt("Glossary"))
    def myndaris_glossary(self, search='', letter='', only_results='', **kwargs):
        return self._render_glossary(None, search, letter, only_results)

    @http.route('/glossary/category/<model("myndaris.glossary.category"):category>', type='http', auth='public',
                website=True, readonly=True, sitemap=False)
    def myndaris_glossary_category(self, category, search='', letter='', only_results='', **kwargs):
        return self._render_glossary(category, search, letter, only_results)

    def _render_glossary(self, category, search, letter, only_results):
        """ Return the page with all the terms, or with those of a category. """
        website = request.website
        is_editor = self._is_editor()
        all_entries = entries = self._get_entries(website)
        if category:
            entries = [entry for entry in entries if category.id in entry['category_ids']]
            if not entries and not is_editor:
                raise request.not_found()
        search = ' '.join(search.split())[:100]
        slug = request.env['ir.http']._slug
        url = f'/glossary/category/{slug(category)}' if category else '/glossary'
        values = {
            'glossary_url': url,
            'category': category,
            'search': search,
            'is_editor': is_editor,
            **self._get_shown_entries(website, entries, url, search, letter),
        }
        if only_results:
            # The search asks for this part of the page while the visitor writes.
            response = request.render('myndaris_glossary.results', values)
            response.headers['X-Robots-Tag'] = 'noindex'
            return response

        category_ids = {category_id for entry in all_entries for category_id in entry['category_ids']}
        categories = request.env['myndaris.glossary.category'].search([('id', 'in', list(category_ids))])
        values.update({
            'has_terms': bool(all_entries),
            'categories': categories,
            'category_urls': {item.id: f'/glossary/category/{slug(item)}' for item in categories},
            'additional_title': category.name if category else _("Glossary from A to Z"),
            'website_meta_description': '' if category and category.description else self._get_description(entries),
            'glossary_data': self._to_json([self._get_set_data(website, url, category, values)]) if entries else False,
        })
        if category:
            values['main_object'] = category
        return request.render('myndaris_glossary.glossary', values)

    def _get_shown_entries(self, website, entries, url, search, letter):
        """ Return the results of the search, or the terms grouped by letter. """
        if search:
            found = website._search_myndaris_glossary(entries, search)
            return {'results': found[:MAX_RESULTS], 'results_count': len(found), 'groups': [], 'letters': []}
        groups = {}
        for entry in entries:
            groups.setdefault(entry['letter'], []).append(entry)
        current = None
        address = '#glossary-%s'
        shown = groups
        if len(entries) > MAX_TERMS_IN_PAGE:
            current = letter if letter in groups else next(iter(groups))
            address = f'{url}?letter=%s'
            shown = [current]
        return {
            'results': [],
            'groups': [(item, groups[item]) for item in shown],
            'letters': [(item, address % quote(item) if item in groups else None) for item in get_alphabet(groups)],
            'current_letter': current,
        }

    def _get_description(self, entries):
        """ Return the description for search engines: how many terms there are, and some of them. """
        if not entries:
            return ''
        names = ', '.join(entry['name'] for entry in entries[:8])
        if len(entries) <= 8:
            return _("Clear definitions of %(names)s.", names=names)
        return _("Clear definitions of %(count)s terms: %(names)s and more.", count=len(entries), names=names)

    @http.route('/glossary/<model("myndaris.glossary.term"):term>', type='http', auth='public', website=True,
                readonly=True, sitemap=False)
    def myndaris_glossary_term(self, term, **kwargs):
        website = request.website
        entries = self._get_entries(website)
        position = next((i for i, entry in enumerate(entries) if entry['id'] == term.id), None)
        if position is None:
            raise request.not_found()
        entry = entries[position]
        url = self._get_absolute_url(website, entry['url'])
        category = term.category_ids[:1]
        category_url = category and f"/glossary/category/{request.env['ir.http']._slug(category)}"
        related, is_same_category = self._get_related(term, entries)
        return request.render('myndaris_glossary.term', {
            'main_object': term,
            'additional_title': _("%s: Meaning and Definition", term.name),
            'term': term,
            'entry': entry,
            'category': category,
            'category_url': category_url,
            'related': related,
            'related_is_category': is_same_category,
            'previous_entry': entries[position - 1] if position else None,
            'next_entry': entries[position + 1] if position + 1 < len(entries) else None,
            'is_editor': self._is_editor(),
            'term_data': self._to_json([
                self._get_term_data(website, entry, url),
                self._get_breadcrumb_data(website, term, url, category, category_url),
            ]),
        })

    def _get_related(self, term, entries):
        """ Return the related terms that the visitor can see or, without them, others of the same category. """
        # sudo: only the identifiers are read. What is shown comes from the terms that the visitor can see.
        related_ids = set((term.sudo().related_ids | term.sudo().related_from_ids).ids)
        related = [entry for entry in entries if entry['id'] in related_ids]
        if related:
            return related, False
        category_ids = set(term.category_ids.ids)
        others = [entry for entry in entries if entry['id'] != term.id and category_ids & set(entry['category_ids'])]
        return others[:MAX_RELATED], True

    # === DATA FOR SEARCH ENGINES === #

    def _to_json(self, items):
        return json_scriptsafe.dumps({'@context': 'https://schema.org', '@graph': items}, ensure_ascii=False)

    def _get_absolute_url(self, website, path):
        return website.get_base_url() + request.env['ir.http']._url_for(path)

    def _get_set_data(self, website, url, category, values):
        """ Return the glossary with the terms of the page: https://schema.org/DefinedTermSet """
        absolute_url = self._get_absolute_url(website, url)
        shown = values['results'] + [entry for _letter, entries in values['groups'] for entry in entries]
        return {
            '@type': 'DefinedTermSet',
            '@id': f'{absolute_url}#glossary',
            'url': absolute_url,
            'name': category.name if category else _("Glossary of %s", website.name),
            'hasDefinedTerm': [{
                '@type': 'DefinedTerm',
                'name': entry['name'],
                'url': self._get_absolute_url(website, entry['url']),
            } for entry in shown],
        }

    def _get_term_data(self, website, entry, url):
        """ Return the term: https://schema.org/DefinedTerm """
        glossary_url = self._get_absolute_url(website, '/glossary')
        data = {
            '@type': 'DefinedTerm',
            '@id': f'{url}#term',
            'url': url,
            'name': entry['name'],
            'description': entry['definition'],
            'inDefinedTermSet': {
                '@type': 'DefinedTermSet',
                '@id': f'{glossary_url}#glossary',
                'name': _("Glossary of %s", website.name),
                'url': glossary_url,
            },
        }
        if entry['names'][1:]:
            data['alternateName'] = entry['names'][1:]
        return data

    def _get_breadcrumb_data(self, website, term, url, category, category_url):
        levels = [(_("Glossary"), self._get_absolute_url(website, '/glossary'))]
        if category:
            levels.append((category.name, self._get_absolute_url(website, category_url)))
        levels.append((term.name, url))
        return {
            '@type': 'BreadcrumbList',
            'itemListElement': [
                {'@type': 'ListItem', 'position': position, 'name': name, 'item': item}
                for position, (name, item) in enumerate(levels, start=1)
            ],
        }
