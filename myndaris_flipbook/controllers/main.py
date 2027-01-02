from odoo import _, fields, http
from odoo.http import request
from odoo.tools.translate import LazyTranslate

_lt = LazyTranslate(__name__)

MAX_ID = 2 ** 31 - 1
# Name in the session of the flipbooks that this visitor has opened today, so that each one is counted once.
SESSION_KEY = 'myndaris_flipbook_visits'
MAX_SESSION_VISITS = 50


class Flipbooks(http.Controller):

    def _sitemap_flipbooks(env, rule, qs):  # noqa: B902 - Odoo calls it without a controller
        flipbooks = env['website'].get_current_website()._get_myndaris_flipbooks()
        pages = [{'loc': '/flipbook'}] if flipbooks else []
        pages += [{'loc': flipbook.website_url, 'lastmod': flipbook.write_date.date()} for flipbook in flipbooks]
        for page in pages:
            if not qs or qs.lower() in page['loc'].lower():
                yield page

    # === PAGES === #

    @http.route('/flipbook', type='http', auth='public', website=True, readonly=True, sitemap=_sitemap_flipbooks,
                list_as_website_content=_lt("Flipbooks"))
    def myndaris_flipbooks(self, **kwargs):
        website = request.website
        return request.render('myndaris_flipbook.flipbooks', {
            'additional_title': _("Publications"),
            'items': website._get_myndaris_flipbooks()._get_public_values(),
            'is_flipbook_manager': website._is_myndaris_flipbook_manager(),
        })

    @http.route('/flipbook/<string:slug>', type='http', auth='public', website=True, readonly=True, sitemap=False)
    def myndaris_flipbook(self, slug, **kwargs):
        flipbook_id = request.env['ir.http']._unslug(slug)[1] or 0
        flipbook = self._find_flipbook(flipbook_id)
        if flipbook.website_url != f'/flipbook/{slug}':
            return request.redirect(flipbook.website_url, code=301)
        item = flipbook._get_public_values()[0]
        if request.website._is_myndaris_flipbook_manager():
            # Those who manage the flipbooks work with their own permissions in the website editor.
            flipbook = flipbook.sudo(False)
        return request.render('myndaris_flipbook.flipbook_page', {
            'main_object': flipbook,
            'flipbook': flipbook,
            'item': item,
        })

    @http.route('/flipbook/block', type='http', auth='public', website=True, readonly=True, sitemap=False,
                multilang=False, methods=['GET'])
    def myndaris_flipbook_block(self, flipbook='', design='', **kwargs):
        """ Return the content of the block of the website editor. """
        flipbook_id = int(flipbook) if flipbook.isascii() and flipbook.isdecimal() and len(flipbook) < 10 else 0
        found = request.website._get_myndaris_flipbooks([('id', '=', flipbook_id)])
        return request.render('myndaris_flipbook.flipbook_block', {
            'items': found._get_public_values(),
            'design': 'cover' if design == 'cover' else 'book',
            # The visitors do not see anything when there is nothing to show.
            'show_help': request.env.user.has_group('website.group_website_restricted_editor'),
        }, headers={'X-Robots-Tag': 'noindex'})

    # === FILES === #

    @http.route('/flipbook/<int:flipbook_id>/pdf', type='http', auth='public', website=True, readonly=True,
                sitemap=False, multilang=False, methods=['GET'])
    def myndaris_flipbook_pdf(self, flipbook_id, download=None, v=None, **kwargs):
        flipbook = self._find_flipbook(flipbook_id)
        stream = request.env['ir.binary']._get_stream_from(
            flipbook, 'pdf', filename=self._get_filename(flipbook), mimetype='application/pdf')
        response = stream.get_response(
            as_attachment=bool(download and flipbook.show_download), max_age=86400 if v else None)
        # It tells the viewer that it can ask for the parts of the file that it needs, instead of the whole file.
        response.headers['Accept-Ranges'] = 'bytes'
        return response

    @http.route('/flipbook/<int:flipbook_id>/cover', type='http', auth='public', website=True, readonly=True,
                sitemap=False, multilang=False, methods=['GET'])
    def myndaris_flipbook_cover(self, flipbook_id, v=None, **kwargs):
        flipbook = self._find_flipbook(flipbook_id)
        field_name = flipbook._get_cover_field()
        if not field_name:
            raise request.not_found()
        stream = request.env['ir.binary']._get_image_stream_from(flipbook, field_name)
        return stream.get_response(max_age=86400 if v else None)

    # === VISITS === #

    @http.route('/flipbook/<int:flipbook_id>/visit', type='http', auth='public', website=True, sitemap=False,
                multilang=False, methods=['POST'])
    def myndaris_flipbook_visit(self, flipbook_id, **kwargs):
        """ Count one visit per visitor and day. The viewer calls it when it shows the first pages. """
        flipbook = self._find_flipbook(flipbook_id)
        website = request.website
        # sudo: visitors cannot read the company, and only its time zone is needed.
        today = fields.Date.context_today(flipbook.with_context(tz=website.sudo().company_id.partner_id.tz))
        seen = request.session.get(SESSION_KEY) or {}
        seen_today = seen.get('ids', []) if seen.get('date') == str(today) else []
        if (flipbook.id not in seen_today and len(seen_today) < MAX_SESSION_VISITS
                and not website._is_myndaris_flipbook_manager() and not request.env['ir.http'].is_a_bot()):
            request.session[SESSION_KEY] = {'date': str(today), 'ids': [*seen_today, flipbook.id]}
            request.env['myndaris.flipbook.visit'].sudo()._add_one(flipbook, today)
        return request.make_response('', status=204)

    # === HELPERS === #

    def _find_flipbook(self, flipbook_id):
        """ Return the flipbook as the superuser, or the page of error 404 if the visitor cannot see it. """
        flipbook = request.website._get_myndaris_flipbooks(
            [('id', '=', flipbook_id)]) if 0 < flipbook_id <= MAX_ID else None
        if not flipbook:
            raise request.not_found()
        return flipbook

    def _get_filename(self, flipbook):
        name = flipbook.pdf_name or flipbook.name
        return name if name.lower().endswith('.pdf') else f'{name}.pdf'
