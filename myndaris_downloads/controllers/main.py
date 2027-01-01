import logging
from urllib.parse import urlencode

from odoo import _, fields, http
from odoo.http import request
from odoo.tools import email_normalize, format_date
from odoo.tools.json import scriptsafe as json_scriptsafe
from odoo.tools.translate import LazyTranslate

from ..tools import INLINE_MIMETYPES, MAX_ID, format_size, get_extension
from .limits import is_visitor_limit_reached

_logger = logging.getLogger(__name__)
_lt = LazyTranslate(__name__)

DOCUMENTS_PER_PAGE = 24
# Documents of each category on the first page, where all the categories are shown.
DOCUMENTS_PER_SECTION = 6
BLOCK_LIMITS = ('3', '6', '9', '12', '24')
MAX_SEARCH_WORDS = 6
FIELD_MAX_LENGTH = {'name': 100, 'email': 254, 'company_name': 120}
# Number of the answer to the form in the session of the visitor, so that it is only asked once.
SESSION_KEY = 'myndaris_downloads_answer'


class Downloads(http.Controller):

    # === LIST === #

    def _sitemap_downloads(env, rule, qs):  # noqa: B902 - Odoo calls it without a controller
        website = env['website'].get_current_website()
        documents = website._get_myndaris_downloads()
        pages = [{'loc': '/downloads'}] if documents else []
        categories = documents.category_id._get_public(website)
        pages += [{'loc': category._get_public_path(website)} for category in categories]
        pages += [{'loc': document.website_url, 'lastmod': document.write_date.date()} for document in documents]
        for page in pages:
            if not qs or qs.lower() in page['loc'].lower():
                yield page

    @http.route([
        '/downloads',
        '/downloads/page/<int:page>',
        '/downloads/category/<string:slug>',
        '/downloads/category/<string:slug>/page/<int:page>',
    ], type='http', auth='public', website=True, readonly=True,
        sitemap=_sitemap_downloads, list_as_website_content=_lt("Downloads"))
    def myndaris_downloads(self, slug=None, page=1, search='', kind='', language='', **kwargs):
        website = request.website
        # sudo: visitors have no access to the documents. The domain only has what they can see.
        Download = request.env['myndaris.download'].sudo()
        visible = website._get_myndaris_downloads_domain()
        category_ids = [category.id for category, in Download._read_group(visible, ['category_id']) if category]
        categories = request.env['myndaris.download.category'].sudo().browse(category_ids)._get_public(website)
        category = categories.browse()
        if slug:
            category = categories.filtered(lambda item: item.id == self._get_slug_id(slug))
            if not category:
                raise request.not_found()
            if (path := category._get_public_path(website)) != f'/downloads/category/{slug}':
                return request.redirect(path, code=301)

        kinds = {kind_ for kind_, in Download._read_group(visible, ['file_type'])}
        kinds = [(key, label) for key, label in self._get_kind_labels() if key in kinds]
        languages = sorted((
            (str(lang.id), lang.name.split(' / ')[-1])
            for lang, in Download._read_group(visible, ['language_ids']) if lang), key=lambda item: item[1].lower())

        # What the visitor chose. Anything that is not one of the options is ignored.
        search = ' '.join(search.replace('\x00', '').split())[:100]
        kind = kind if kind in dict(kinds) else ''
        language = language if language in dict(languages) else ''
        filters = {key: value for key, value in {
            'search': search, 'kind': kind, 'language': language}.items() if value}
        query = f'?{urlencode(filters)}' if filters else ''

        domain = visible + self._get_search_domain(search)
        if kind:
            domain.append(('file_type', '=', kind))
        if language:
            domain.append(('language_ids', 'in', [int(language)]))
        counts = dict(Download._read_group(domain, ['category_id'], ['__count']))

        has_answered = bool(self._get_answer(website))
        url = category._get_public_path(website) if category else '/downloads'
        sections = []
        pager = None
        total = sum(counts.values())
        others = total - sum(counts.get(item, 0) for item in categories)
        if categories and not category and not filters and page == 1 and others <= DOCUMENTS_PER_PAGE:
            # The first page shows something of each category, and all the documents without one.
            for item in categories:
                documents = Download.search([*visible, ('category_id', '=', item.id)], limit=DOCUMENTS_PER_SECTION)
                sections.append({
                    'category': item,
                    'url': item._get_public_path(website),
                    'count': counts.get(item, 0),
                    'items': documents._get_public_values(website, has_answered),
                })
            if others:
                documents = Download.search([*visible, ('category_id', 'not in', categories.ids)])
                sections.append({'items': documents._get_public_values(website, has_answered), 'is_others': True})
        else:
            if category:
                domain.append(('category_id', '=', category.id))
            total = Download.search_count(domain)
            pager = website.pager(url=url, total=total, page=page, step=DOCUMENTS_PER_PAGE, url_args=filters)
            documents = Download.search(domain, limit=DOCUMENTS_PER_PAGE, offset=pager['offset'])
            if documents:
                sections.append({'items': documents._get_public_values(website, has_answered)})

        return request.render('myndaris_downloads.downloads', {
            **({'main_object': category} if category else {}),
            'additional_title': category.name if category else _("Downloads"),
            'sections': sections,
            'sections_limit': DOCUMENTS_PER_SECTION,
            'total': total,
            'has_documents': bool(kinds),
            'category': category,
            'categories': [(item, item._get_public_path(website) + query, counts.get(item, 0)) for item in categories],
            'all_count': sum(counts.values()),
            'all_url': '/downloads' + query,
            'kinds': kinds,
            'languages': languages,
            'filters': filters,
            'filters_query': query,
            'filters_url': url,
            'pager': pager,
            'design': website.myndaris_downloads_design,
            'is_downloads_manager': website._is_myndaris_downloads_manager(),
            'page_data': self._get_breadcrumb_data(website, category) if category else None,
        })

    @http.route('/downloads/block', type='http', auth='public', website=True, readonly=True, sitemap=False,
                multilang=False, methods=['GET'])
    def myndaris_downloads_block(self, categories='', documents='', design='', limit='', **kwargs):
        """ Return the content of the block of the website editor. """
        website = request.website
        document_ids, category_ids = self._parse_ids(documents), self._parse_ids(categories)
        if document_ids:
            found = website._get_myndaris_downloads([('id', 'in', document_ids)]).sorted(
                lambda item: document_ids.index(item.id))
        else:
            limit = int(limit) if limit in BLOCK_LIMITS else 6
            domain = [('category_id', 'in', category_ids)] if category_ids else []
            found = website._get_myndaris_downloads(domain, limit=limit)
        return request.render('myndaris_downloads.downloads_block', {
            'items': found._get_public_values(website, bool(self._get_answer(website))),
            'design': 'table' if design == 'table' else 'cards',
            # The visitors do not see anything when there is nothing to show.
            'show_help': request.env.user.has_group('website.group_website_restricted_editor'),
        }, headers={'X-Robots-Tag': 'noindex'})

    # === DOCUMENT === #

    @http.route('/downloads/<string:slug>', type='http', auth='public', website=True, readonly=True, sitemap=False)
    def myndaris_download(self, slug, **kwargs):
        website = request.website
        document = self._find_document(slug, website)
        if document.website_url != f'/downloads/{slug}':
            return request.redirect(document.website_url, code=301)
        return self._render_document(document, website, is_ready=bool(kwargs.get('ready')))

    @http.route('/downloads/<string:slug>/form', type='http', auth='public', website=True, methods=['GET', 'POST'],
                sitemap=False)
    def myndaris_download_form(self, slug, **post):
        website = request.website
        document = self._find_document(slug, website)
        url = f'{document.website_url}#download'
        # The robots that fill in the hidden field go back to the page, without any message.
        if (request.httprequest.method != 'POST' or document.access != 'form' or post.get('myndaris_downloads_extra')):
            return request.redirect(url)
        ready_url = f'{document.website_url}?ready=1#download'
        if self._get_answer(website):
            # Somebody has pressed the button twice.
            return request.redirect(ready_url)
        values, errors = self._validate(post)
        Answer = request.env['myndaris.download.answer'].sudo()
        if not errors and (is_visitor_limit_reached() or Answer._is_hour_limit_reached(website)):
            errors['common'] = _("We are receiving many forms at this moment. Please try again in one hour.")
        if errors:
            return self._render_document(document, website, form_values=values, errors=errors)
        answer = Answer.create({
            **values,
            'consent_text': website._get_myndaris_downloads_consent(),
            'document_ids': [(4, document.id)],
            'website_id': website.id,
            'company_id': website.company_id.id,
        })
        request.session[SESSION_KEY] = answer.id
        if website.myndaris_downloads_create_lead and answer.has_crm:
            try:
                with request.env.cr.savepoint():
                    answer._create_lead()
            except Exception:
                # The visitor gets the document anyway, and the opportunity can be created from the answer.
                _logger.exception("Downloads: the opportunity of the answer %s could not be created", answer.id)
        return request.redirect(ready_url)

    @http.route([
        '/downloads/<string:slug>/file',
        '/downloads/<string:slug>/file/<int:version_id>',
    ], type='http', auth='public', website=True, sitemap=False, multilang=False, methods=['GET'])
    def myndaris_download_file(self, slug, version_id=None, **kwargs):
        """ Give the file, after checking every time that the visitor can have it. """
        website = request.website
        # sudo: nobody has access to the files except those who manage them.
        document = self._find_document(slug, website).sudo()
        answer = self._get_answer(website)
        if document._get_visitor_access(website, bool(answer)) != 'granted':
            return request.redirect(f'{document.website_url}#download')
        is_manager = website._is_myndaris_downloads_manager()
        version = document.version_id
        if version_id and version_id != version.id:
            versions = document.version_ids if is_manager else document._get_older_versions()
            version = versions.filtered(lambda item: item.id == version_id)
        if not version:
            raise request.not_found()

        extension = get_extension(version.filename)
        stream = request.env['ir.binary']._get_stream_from(
            version, 'file', filename=version.filename,
            mimetype=INLINE_MIMETYPES.get(extension, 'application/octet-stream'))
        response = stream.get_response(as_attachment=not (kwargs.get('open') and extension in INLINE_MIMETYPES))
        # Browsers ask for some files in several parts, and only the first one counts.
        is_start = request.httprequest.headers.get('Range', 'bytes=0-').startswith('bytes=0-')
        if (request.httprequest.method == 'GET' and response.status_code in (200, 206) and is_start and not is_manager
                and not request.env['ir.http'].is_a_bot()):
            # sudo: visitors cannot read the company, and only its time zone is needed.
            today = fields.Date.context_today(document.with_context(tz=website.sudo().company_id.partner_id.tz))
            request.env['myndaris.download.count'].sudo()._add_one(document, today)
            if document.access == 'form' and document not in answer.document_ids:
                answer._add_document(document)
        return response

    @http.route('/downloads/<int:document_id>/cover', type='http', auth='public', website=True, readonly=True,
                sitemap=False, multilang=False, methods=['GET'])
    def myndaris_download_cover(self, document_id, size='', **kwargs):
        # sudo: the covers are only given here, to those who can see the document.
        document = self._find_document(str(document_id), request.website).sudo()
        if not document.cover_small:
            raise request.not_found()
        stream = request.env['ir.binary']._get_image_stream_from(document, 'cover' if size == 'big' else 'cover_small')
        return stream.get_response(max_age=86400)

    # === HELPERS === #

    def _parse_ids(self, text):
        """ Return the numbers of a list such as "3,7". """
        return [int(number) for number in text.split(',')[:24] if number.isascii() and number.isdecimal()
                and 0 < int(number) <= MAX_ID]

    def _get_slug_id(self, slug):
        record_id = request.env['ir.http']._unslug(slug)[1] or 0
        return record_id if 0 < record_id <= MAX_ID else 0

    def _find_document(self, slug, website):
        """ Return the document of an address, or the page of error 404 if the visitor cannot know that it exists. """
        # sudo: visitors have no access to the documents. The domain only has what they can see.
        document = request.env['myndaris.download'].sudo().browse(self._get_slug_id(slug)).exists()
        document = document.filtered_domain(website._get_myndaris_downloads_domain())
        if document and website._is_myndaris_downloads_manager():
            # Those who manage the documents work with their own permissions, also in the website editor.
            document = document.sudo(False)._filtered_access('read')
        if not document:
            raise request.not_found()
        return document

    def _get_answer(self, website):
        """ Return the form that this visitor has filled in, if it has not been deleted. """
        # sudo: visitors have no access to the answers. The session proves that it is theirs.
        answer = request.env['myndaris.download.answer'].sudo().browse(request.session.get(SESSION_KEY))
        return answer.exists().filtered(lambda item: item.website_id.id == website.id)

    def _get_kind_labels(self):
        return request.env['myndaris.download']._fields['file_type']._description_selection(request.env)

    def _get_search_domain(self, search):
        """ Every word must be in one of the texts of the document. """
        domain = []
        for word in search.split()[:MAX_SEARCH_WORDS]:
            domain += ['|', '|', '|', '|', ('name', 'ilike', word), ('summary', 'ilike', word),
                       ('keywords', 'ilike', word), ('category_id.name', 'ilike', word),
                       ('version_id.filename', 'ilike', word)]
        return domain

    def _validate(self, post):
        """ Check what the visitor has written.

        :return: the values of the answer and the error messages by field name
        """
        values = {}
        for name, max_length in FIELD_MAX_LENGTH.items():
            value = post.get(name)
            value = value.replace('\x00', '') if isinstance(value, str) else ''
            values[name] = ' '.join(value.split())[:max_length]
        errors = {}
        if len(values['name']) < 2:
            errors['name'] = _("Please write your name.")
        if email := email_normalize(values['email']):
            values['email'] = email
        else:
            errors['email'] = _("Please write a valid email address.")
        if not post.get('consent'):
            errors['consent'] = _("Please accept this text to get the document.")
        return values, errors

    def _render_document(self, document, website, form_values=None, errors=None, is_ready=False):
        user = request.env.user
        answer = self._get_answer(website)
        item = document._get_public_values(website, bool(answer))[0]
        if form_values is None and not user._is_public():
            form_values = {
                'name': user.name, 'email': user.email, 'company_name': user.partner_id.commercial_company_name}
        # sudo: visitors have no access to the versions, and only these values are shown.
        document_sudo = document.sudo()
        category = document_sudo.category_id._get_public(website)
        response = request.render('myndaris_downloads.download_page', {
            'main_object': document,
            'document': document,
            'item': item,
            'version': document_sudo.version_id,
            'old_versions': [{
                'name': version.name or version.filename,
                'date': format_date(request.env, version.date),
                'size': format_size(request.env, version.file_size),
                'notes': version.notes,
                'url': document._get_file_path(version),
            } for version in document_sudo._get_older_versions()],
            'category': category,
            'category_url': category and category._get_public_path(website),
            'related': document._get_related(website)._get_public_values(website, bool(answer)),
            'products': document._get_shop_products(website),
            'login_url': f"/web/login?{urlencode({'redirect': request.httprequest.path})}",
            'consent': document.access == 'form' and website._get_myndaris_downloads_consent(),
            'form_values': form_values or {},
            'errors': errors or {},
            'field_max_length': FIELD_MAX_LENGTH,
            'is_ready': is_ready and item['access'] == 'granted',
            'is_downloads_manager': website._is_myndaris_downloads_manager(),
            'page_data': self._get_breadcrumb_data(website, category, document),
        })
        if errors or is_ready:
            response.headers['Cache-Control'] = 'no-store'
        return response

    def _get_breadcrumb_data(self, website, category, document=None):
        """ Return the place of the page in the website for the search engines. """
        levels = [(_("Downloads"), '/downloads')]
        if category:
            levels.append((category.name, category._get_public_path(website)))
        if document:
            levels.append((document.name, document.website_url))
        localize = request.env['ir.http']._url_localized
        return json_scriptsafe.dumps({
            '@context': 'https://schema.org',
            '@type': 'BreadcrumbList',
            'itemListElement': [{
                '@type': 'ListItem',
                'position': position,
                'name': name,
                'item': localize(url=path, lang_code=request.lang.code, canonical_domain=website.get_base_url()),
            } for position, (name, path) in enumerate(levels, start=1)],
        }, ensure_ascii=False)
