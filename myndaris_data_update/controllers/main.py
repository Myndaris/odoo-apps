import threading
import time

from odoo import _, http
from odoo.http import request
from odoo.tools.misc import hash_sign, verify_hash_signed

from odoo.addons.myndaris_data_update.models.data_update_page import COMMENT_SIZE, SIZES

# Wrong links of one visitor (IP address) in an hour that receive the complete page. After that, the
# answer is a short text. The valid links always work.
MAX_WRONG_HOUR = 60
# Times of the last wrong links by database and IP address. They are only kept in the memory of the
# server, for one hour.
_wrong_links = {}
_wrong_links_lock = threading.Lock()

LINKS_KEY = 'myndaris_data_links'
THANKS_KEY = 'myndaris_data_thanks'


class DataUpdateController(http.Controller):

    # === ROUTES === #

    @http.route(
        '/data-update/<string:token>', type='http', auth='public', methods=['GET'], website=True,
        multilang=False, sitemap=False)
    def data_update_start(self, token, **kwargs):
        """The link of the email: go on to the page in the language of the contact.

        The secret part stays in the session of the visitor. In the address of the page, the
        statistics of the website would read it.
        """
        update_sudo = request.env['myndaris.data.update'].sudo()._find_by_token(token)
        if not update_sudo and self._is_insisting():
            return self._protect(request.make_response(
                _("This link is not valid."), status=429,
                headers=[('Content-Type', 'text/plain; charset=utf-8')]))
        if update_sudo:
            request.session[LINKS_KEY] = {
                **request.session.get(LINKS_KEY, {}), str(update_sudo.id): token}
        path = f'/data-update/check/{update_sudo.id or 0}'
        if update_sudo.lang in request.env['res.lang']._get_frontend():
            path = request.env['ir.http']._url_for(path, update_sudo.lang)
        return self._protect(request.redirect(path))

    @http.route(
        '/data-update/check/<int:update_id>', type='http', auth='public', methods=['GET', 'POST'],
        website=True, sitemap=False)
    def data_update_check(self, update_id, edit=None, **post):
        """The page with the data, and its answer. The buttons send it with POST, so the programs
        that open the links of the emails cannot answer."""
        token = request.session.get(LINKS_KEY, {}).get(str(update_id))
        update_sudo = request.env['myndaris.data.update'].sudo()._find_by_token(token)
        self._use_lang(update_sudo.lang)
        update_sudo = update_sudo.with_context(lang=request.env.lang)
        if not update_sudo:
            return self._render_closed()
        if request.httprequest.method != 'POST':
            if request.httprequest.method == 'GET' and not request.env.user._is_internal():
                update_sudo._mark_opened()
            return self._render_page(update_sudo, edit=bool(edit))

        post = {name: value for name, value in post.items() if isinstance(value, str)}
        answered_by = self._clean_line(post.get('answered_by'))
        if post.get('confirm'):
            changes, comment = [], ''
        else:
            comment = self._clean_comment(post.get('comment'))
            seen = self._read_seen(update_sudo, post.get('seen'))
            changes, errors, values = update_sudo._read_answer(post, seen)
            if errors:
                values.update(answered_by=answered_by, comment=comment)
                return self._render_page(
                    update_sudo, edit=True, seen=seen, values=values, errors=errors)
        update_sudo._register_answer(
            answered_by or update_sudo.recipient_id.name or update_sudo.email, changes, comment)
        request.session[THANKS_KEY] = {
            'company_id': update_sudo.company_id.id, 'lang': update_sudo.lang}
        return request.redirect(request.env['ir.http']._url_for('/data-update/thanks'))

    @http.route(
        '/data-update/thanks', type='http', auth='public', methods=['GET'], website=True,
        sitemap=False)
    def data_update_thanks(self, **kwargs):
        answer = request.session.get(THANKS_KEY, {})
        self._use_lang(answer.get('lang'))
        # sudo: only to show the name and the logo of the company that asked.
        company_sudo = request.env['res.company'].sudo().browse(
            answer.get('company_id') or []).exists()
        return self._render(
            'myndaris_data_update.page_thanks', company_sudo or request.env.company.sudo(), {})

    @http.route(
        '/data-update/preview/<int:partner_id>', type='http', auth='user', methods=['GET'],
        website=True, sitemap=False)
    def data_update_preview(self, partner_id, company_id=None, edit=None, **kwargs):
        """Show the users the page as the customer sees it. Its buttons do nothing."""
        if not request.env.user.has_group('base.group_partner_manager'):
            raise request.not_found()
        partner = request.env['res.partner'].browse(partner_id if partner_id < 2**31 else []).exists()
        if not partner or not partner.has_access('read'):
            raise request.not_found()
        companies = request.env.user.company_ids
        company = companies.filtered(lambda c: str(c.id) == company_id) or request.env.user.company_id
        update = request.env['myndaris.data.update'].new({
            'partner_id': partner.id,
            'recipient_id': partner.id,
            'company_id': company.id,
            'email': partner.email,
        })
        return self._render_page(
            update, edit=bool(edit),
            preview_url=f'/data-update/preview/{partner.id}?company_id={company.id}')

    @http.route(
        '/data-update/states/<int:country_id>', type='http', auth='public', methods=['GET'],
        sitemap=False)
    def data_update_states(self, country_id, **kwargs):
        """States of a country, for the form."""
        states = request.env['res.country.state'].sudo().search(
            [('country_id', '=', country_id if country_id < 2**31 else False)], order='name')
        return request.make_json_response([[state.id, state.name] for state in states])

    # === HELPERS === #

    def _is_insisting(self):
        """Count a wrong link and say whether this visitor has tried too many."""
        key = (request.env.cr.dbname, request.httprequest.remote_addr)
        now = time.monotonic()
        with _wrong_links_lock:
            for other_key, times in list(_wrong_links.items()):
                if times[-1] < now - 3600:
                    del _wrong_links[other_key]
            recent = [moment for moment in _wrong_links.get(key, ()) if moment >= now - 3600]
            _wrong_links[key] = [*recent[-MAX_WRONG_HOUR:], now]
        return len(recent) >= MAX_WRONG_HOUR

    def _use_lang(self, lang):
        """Show the page in the language of the contact although the website does not publish it.
        Those that it publishes are already in the address."""
        Lang = request.env['res.lang']
        if lang in dict(Lang.get_installed()) and lang not in Lang._get_frontend():
            request.update_context(lang=lang)

    def _sign_seen(self, update, values):
        """The form brings back what it showed, signed, to know what the customer has changed."""
        return hash_sign(request.env(su=True), f'myndaris_data_update-{update.id}', values)

    def _read_seen(self, update, payload):
        try:
            return verify_hash_signed(
                request.env(su=True), f'myndaris_data_update-{update.id}', payload or '')
        except ValueError:
            return None

    def _clean_line(self, value):
        value = ''.join(char if char.isprintable() else ' ' for char in value or '')
        return ' '.join(value.split())[:SIZES['name']]

    def _clean_comment(self, value):
        text = ''.join(char for char in value or '' if char.isprintable() or char == '\n')
        return text.strip()[:COMMENT_SIZE]

    def _render_page(
        self, update, edit=False, seen=None, values=None, errors=None, preview_url=None,
    ):
        page = update._get_page()
        edit = edit and page['can_correct']
        page_url = request.env['ir.http']._url_for(
            preview_url or f'/data-update/check/{update.id}')
        qcontext = {
            'data_update': update,
            'page': page,
            'page_url': page_url,
            'edit_url': f"{page_url}{'&' if '?' in page_url else '?'}edit=1",
            'errors': errors or {},
            'is_preview': bool(preview_url),
        }
        if edit:
            seen = seen or update._get_form_values()
            values = {
                **seen,
                # With the email of the company, nobody knows who is going to answer.
                'answered_by': (
                    '' if update.recipient_id == update.partner_id
                    else update.recipient_id.name or ''),
                **(values or {}),
            }
            countries = request.env['res.country'].sudo().search([])
            country_ids = {
                int(value) for name, value in values.items()
                if name.endswith('country_id') and value.isdecimal()}
            qcontext.update({
                'values': values,
                'signed_seen': '' if preview_url else self._sign_seen(update, seen),
                'countries': countries.sorted('name'),
                'states': countries.filtered(lambda country: country.id in country_ids).state_ids,
                'languages': request.env['res.lang'].get_installed(),
                'sizes': {**SIZES, 'comment': COMMENT_SIZE},
            })
        return self._render(
            'myndaris_data_update.page_form' if edit else 'myndaris_data_update.page_check',
            update.company_id.sudo(), qcontext)

    def _render_closed(self):
        """The same page for the links that have expired, were used or have never existed."""
        return self._render(
            'myndaris_data_update.page_closed', request.env.company.sudo(), {})

    def _render(self, template, company_sudo, qcontext):
        return self._protect(request.render(template, {
            'res_company': company_sudo,
            'data_company': company_sudo,
            **qcontext,
        }))

    def _protect(self, response):
        """Keep the page and its address out of search engines, caches and other websites."""
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Referrer-Policy'] = 'same-origin'
        response.headers['X-Robots-Tag'] = 'noindex, nofollow'
        response.headers['X-Frame-Options'] = 'DENY'
        return response
