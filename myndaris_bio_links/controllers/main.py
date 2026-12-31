from odoo import http
from odoo.exceptions import AccessError
from odoo.http import request
from odoo.modules import get_manifest

# Name in the address of each image: field, width, height and whether it is cropped to that size.
IMAGES = {
    'photo': ('photo', 480, 480, True),
    'logo': ('photo', 720, 480, False),
    'cover': ('cover', 1280, 960, False),
    'share': ('share_image', 1200, 630, True),
}
# The biggest id of the database: a bigger number would be an error there, not a record that does not exist.
MAX_ID = 2 ** 31 - 1


class BioLinks(http.Controller):

    def _sitemap_bio_pages(env, rule, qs):
        # sudo: visitors have no access to the model, only to the published pages through this controller.
        pages = env['myndaris.bio.page'].sudo().search([
            ('website_id', '=', env['website'].get_current_website().id), ('is_published', '=', True)])
        for page in pages:
            loc = f'/links/{page.slug}'
            if not qs or qs.lower() in loc:
                yield {'loc': loc, 'lastmod': page.write_date.date()}

    # save_session=False: the page works without a session, so it does not leave its cookie.
    @http.route(
        '/links/<string:slug>', type='http', auth='public', methods=['GET'], website=True,
        sitemap=_sitemap_bio_pages, save_session=False)
    def bio_page(self, slug, **kwargs):
        # sudo: visitors have no access to the model. Only published pages of this website are shown.
        page_sudo = request.env['myndaris.bio.page'].sudo().search([
            ('website_id', '=', request.website.id), ('slug', '=', slug.lower()), ('is_published', '=', True),
        ], limit=1)
        if not page_sudo:
            raise request.not_found()
        return self._render_bio_page(page_sudo, {
            # The visits of the team are not counted.
            'is_counted': not request.env.user._is_internal(),
            'is_indexed': not page_sudo.website_id.domain
                or page_sudo.website_id._is_indexable_url(request.httprequest.url_root),
        })

    @http.route(
        '/links/preview/<int:page_id>', type='http', auth='user', methods=['GET'], website=True,
        multilang=False, sitemap=False)
    def bio_page_preview(self, page_id, **kwargs):
        """ Show the page to whoever can edit it, with the style and colors being chosen in its form. """
        page = self._get_readable_page(page_id)
        languages = request.env['res.lang']._get_frontend()
        if request.env.user.lang in languages:
            request.update_context(lang=request.env.user.lang)
        # sudo: the same values as the public page, that reads fields of the website and its company.
        page_sudo = page.with_context(lang=request.env.lang).sudo()
        return self._render_bio_page(page_sudo, {'is_preview': True}, overrides=kwargs)

    @http.route(
        f'/links/image/<int(max={MAX_ID}):page_id>/<string:kind>', type='http', auth='public', methods=['GET'],
        save_session=False)
    def bio_page_image(self, page_id, kind, v=None, **kwargs):
        if kind not in IMAGES:
            raise request.not_found()
        # sudo: visitors have no access to the model. Only the images of published pages are sent.
        page_sudo = request.env['myndaris.bio.page'].sudo().browse(page_id).exists()
        if not page_sudo.is_published:
            page_sudo = self._get_readable_page(page_id).sudo()
        field_name, width, height, crop = IMAGES[kind]
        if kind == 'share' and not page_sudo.share_image:
            field_name = 'cover'
        if not page_sudo[field_name]:
            raise request.not_found()
        stream = request.env['ir.binary']._get_image_stream_from(
            page_sudo, field_name, width=width, height=height, crop=crop)
        stream.public = page_sudo.is_published
        # The address changes with every edition of the page: browsers can keep the image.
        return stream.get_response(immutable=bool(v) and page_sudo.is_published)

    # Browsers do not let other websites send JSON here, so no CSRF token is needed.
    @http.route('/links/count', type='jsonrpc', auth='public', methods=['POST'], save_session=False)
    def bio_page_count(self, page_id=None, link_id=None, **kwargs):
        """ Add one view of the page, or one click on a link, to the total of the day. """
        if any(not isinstance(value, int) or not 0 < value <= MAX_ID
               for value in (page_id, 1 if link_id is None else link_id)):
            return False
        if request.env.user._is_internal() or request.env['ir.http'].is_a_bot():
            return False
        # sudo: visitors have no access to the models. Nothing about them is read or stored.
        page_sudo = request.env['myndaris.bio.page'].sudo().search(
            [('id', '=', page_id), ('is_published', '=', True)], limit=1)
        link_sudo = request.env['myndaris.bio.link'].sudo()
        if link_id is not None:
            link_sudo = link_sudo.search(
                [('id', '=', link_id), ('page_id', '=', page_sudo.id), ('kind', '!=', 'heading')], limit=1)
        if not page_sudo or (link_id is not None and not link_sudo):
            return False
        return request.env['myndaris.bio.stat'].sudo()._count(page_sudo, link_sudo)

    def _get_readable_page(self, page_id):
        """ Return the page if the current user can read it in the backend. """
        page = request.env['myndaris.bio.page'].browse(page_id).exists()
        try:
            page.check_access('read')
        except AccessError:
            page = page.browse()
        if not page:
            raise request.not_found()
        return page

    def _render_bio_page(self, page_sudo, values, overrides=None):
        # bin_size: the page only needs to know which images there are, not to read them from the disk.
        page_sudo = page_sudo.with_context(bin_size=True)
        IrHttp = request.env['ir.http']
        path = f'/links/{page_sudo.slug}'
        base_url = page_sudo.website_id.get_base_url()
        current = request.env['res.lang']._get_data(code=request.env.lang)
        languages = [{
            'name': lang.name.split('/').pop().strip(),
            'code': lang.code.replace('_', '-'),
            'hreflang': lang.hreflang,
            'is_current': lang.code == current.code,
            'url': IrHttp._url_localized(path, lang_code=lang.code, canonical_domain=base_url),
            # Through the route of Odoo that remembers the chosen language.
            'switch_url': f'/website/lang/{lang.url_code}?r={path}',
        } for lang in request.env['res.lang']._get_frontend().values()]
        return request.render('myndaris_bio_links.bio_page', {
            **page_sudo._get_render_values(overrides),
            'canonical_url': IrHttp._url_localized(path, lang_code=current.code, canonical_domain=base_url),
            'default_url': base_url + path,
            'html_lang': current.code.replace('_', '-'),
            'html_dir': current.direction,
            # Browsers keep the style and the script for days: their address changes with each version.
            'assets_version': get_manifest('myndaris_bio_links')['version'],
            'bio_languages': languages if len(languages) > 1 else [],
            'is_counted': False,
            'is_indexed': True,
            'is_preview': False,
            **values,
        })
