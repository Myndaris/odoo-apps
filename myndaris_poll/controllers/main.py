import csv
import io
import ipaddress

from odoo import _, fields, http
from odoo.http import request
from odoo.http.stream import content_disposition
from odoo.tools.misc import format_datetime, get_lang


class PollController(http.Controller):

    # === PAGES === #

    def sitemap_polls(env, rule, qs):  # noqa: B902 - Odoo calls it without a controller
        website = env.website
        # sudo: visitors have no access to the polls. Only the published ones are listed.
        polls = env['myndaris.poll'].sudo().search([
            ('is_published', '=', True), ('website_id', 'in', [False, website.id])])
        for poll in polls:
            loc = poll.website_url
            if not qs or qs.lower() in loc:
                yield {'loc': loc, 'lastmod': poll.write_date.date()}

    @http.route('/poll/<string:slug>', type='http', auth='public', website=True, sitemap=sitemap_polls)
    def poll_page(self, slug, **kwargs):
        poll = self._get_poll(request.env['ir.http']._unslug(slug)[1])
        if not poll:
            raise request.not_found()
        if slug != request.env['ir.http']._slug(poll):
            url = request.env['ir.http']._url_for(poll.website_url)
            return request.redirect_query(url, request.httprequest.args, code=301)
        return request.render('myndaris_poll.poll_page', {
            'main_object': poll,
            **self._get_poll_values(poll, is_page=True),
        })

    @http.route('/poll/<string:slug>/embed', type='http', auth='public', website=True, sitemap=False)
    def poll_embed(self, slug, **kwargs):
        """ The poll alone, to be shown in a frame of another website. """
        poll = self._get_poll(request.env['ir.http']._unslug(slug)[1])
        if not poll or not poll.embed_enabled:
            raise request.not_found()
        response = request.render('myndaris_poll.poll_embed', {
            **self._get_poll_values(poll),
            'website_name': request.env.website.name,
            # The cookie with the language is not sent from the frames of other websites.
            'url_prefix': f'/{request.lang.url_code}',
        })
        # Browsers give it priority over an X-Frame-Options header added by the web server.
        response.headers['Content-Security-Policy'] = 'frame-ancestors *'
        response.headers['X-Robots-Tag'] = 'noindex'
        return response

    @http.route(
        '/myndaris_poll/image/<int:option_id>', type='http', auth='public', website=True,
        multilang=False, sitemap=False, readonly=True)
    def poll_image(self, option_id, unique=None, **kwargs):
        # sudo: visitors have no access to the answers. Whether they can see the poll is checked below.
        option = request.env['myndaris.poll.option'].sudo().browse(option_id).exists()
        if not option.image_512 or not self._get_poll(option.poll_id.id):
            raise request.not_found()
        stream = request.env['ir.binary']._get_image_stream_from(option, 'image_512')
        return stream.get_response(immutable=bool(unique))

    # === VOTES === #

    # These routes only accept JSON. A browser does not let another website send it, so a vote cannot
    # be sent from the page of somebody else, as with a CSRF token. The token itself needs the session
    # cookie, which browsers do not send from the frames of other websites.

    @http.route('/myndaris_poll/state', type='jsonrpc', auth='public', website=True, readonly=True)
    def poll_state(self, poll_id, mark=False, known=False, is_page=False, is_preview=False):
        """ Return what the visitor can see of the poll now.

        :param mark: the mark kept by the browser if it has voted, or the one received to vote
        :param known: the key of the content that the browser already has
        :param is_preview: whether to ignore a vote from the same device, for the website editor
        """
        return self._get_poll_state(self._get_poll(poll_id), mark, known, is_page, is_preview)

    @http.route('/myndaris_poll/vote', type='jsonrpc', auth='public', website=True)
    def poll_vote(self, poll_id, mark, option_ids, is_page=False):
        poll = self._get_poll(poll_id)
        if not poll:
            error = _("This poll is not available.")
        elif request.env['ir.http'].is_a_bot():
            error = _("Your vote could not be checked. Please reload the page and try again.")
        else:
            error = poll._cast_vote(mark, option_ids, *self._get_visitor())
        return {**self._get_poll_state(poll, mark, False, is_page), 'error': error}

    # === EXPORTS === #

    @http.route('/myndaris_poll/<int:poll_id>/results.csv', type='http', auth='user', readonly=True)
    def poll_export_results(self, poll_id):
        poll = self._get_exported_poll(poll_id)
        _voters, results = poll._get_results()
        return self._make_csv(poll, 'results', [
            [_("Answer"), _("Votes"), _("Percentage")],
            *([option.name, *results[option.id]] for option in poll.option_ids),
        ])

    @http.route('/myndaris_poll/<int:poll_id>/votes.csv', type='http', auth='user', readonly=True)
    def poll_export_votes(self, poll_id):
        poll = self._get_exported_poll(poll_id)
        votes = request.env['myndaris.poll.vote'].search([('poll_id', '=', poll.id)], order='id')
        return self._make_csv(poll, 'votes', [
            [_("Voted on"), *poll.option_ids.mapped('name')],
            *(
                [
                    format_datetime(request.env, vote.create_date, dt_format='yyyy-MM-dd HH:mm:ss'),
                    *(int(option in vote.option_ids) for option in poll.option_ids),
                ]
                for vote in votes
            ),
        ])

    # === HELPERS === #

    def _get_poll(self, poll_id):
        """ Return a published poll of this website, or any poll that the user can edit. """
        Poll = request.env['myndaris.poll']
        poll = Poll.browse(poll_id if type(poll_id) is int else []).exists()
        # sudo: visitors have no access to the polls. They only get what the templates show.
        poll_sudo = poll.sudo()
        if poll and (poll_sudo._is_visible_on(request.env.website) or poll.has_access('write')):
            return poll_sudo
        return Poll.sudo()

    def _get_visitor(self):
        """ Return the internet address and the browser of the visitor.

        If Odoo is behind a web server without the option `proxy_mode`, all the visitors seem to come
        from the address of that server: it is worse than none, because they would share their votes.
        """
        headers = request.httprequest.headers
        address = request.httprequest.remote_addr
        client = headers.get('X-Forwarded-For', '').rpartition(',')[2].strip()
        try:
            if client and client != address and ipaddress.ip_address(address).is_private:
                address = False
        except ValueError:
            address = False
        return address, headers.get('User-Agent', '')

    def _get_poll_values(self, poll, mark=False, is_page=False, is_preview=False):
        visitor = (False, '') if is_preview else self._get_visitor()
        values = poll._get_visitor_values(mark, *visitor, is_page=is_page)
        values['show_credit'] = request.env.website.myndaris_poll_credit
        values['is_visible'] = poll._is_visible_on(request.env.website)
        # In the page as it arrives nothing answers to the buttons yet: its scripts enable them.
        values['is_ready'] = False
        # The content changes if the poll or the situation of the visitor do, but not with each vote.
        values['key'] = '-'.join(str(value) for value in (
            poll.id, poll.state, values['has_voted'], values['can_vote'], values['can_change'],
            values['show_results'], values['vote'].option_ids.ids,
            max(poll.option_ids.mapped('write_date') + [poll.write_date]).timestamp(),
        ))
        return values

    def _get_poll_state(self, poll, mark, known, is_page, is_preview=False):
        Qweb = request.env['ir.qweb'].with_context(inherit_branding=False)
        if not poll:
            can_edit = request.env['myndaris.poll'].has_access('write')
            return {'html': Qweb._render('myndaris_poll.poll_missing') if can_edit else ''}
        values = self._get_poll_values(poll, mark, is_page=bool(is_page), is_preview=is_preview)
        return {
            'key': values['key'],
            'html': False if values['key'] == known else Qweb._render(
                'myndaris_poll.poll_content', {**values, 'is_ready': True}),
            'results': values['results'],
            'total_text': values['total_text'],
            'live': values['live'],
            'change_in': values['change_in'],
            # The browser only keeps the mark after voting.
            'is_mark_used': bool(values['vote']),
            'mark': mark if values['vote'] or poll._hash_mark(mark) else poll._create_mark(),
        }

    def _get_exported_poll(self, poll_id):
        poll = request.env['myndaris.poll'].browse(poll_id).exists()
        if not poll or not poll.has_access('read'):
            raise request.not_found()
        return poll

    def _make_csv(self, poll, content, rows):
        # Excel expects semicolons in the languages that write decimals with a comma.
        delimiter = ';' if get_lang(request.env).decimal_point == ',' else ','
        output = io.StringIO()
        writer = csv.writer(output, delimiter=delimiter)
        for row in rows:
            writer.writerow([
                # Spreadsheets take these texts as formulas.
                f"'{value}" if isinstance(value, str) and value.startswith(('=', '+', '-', '@', '\t', '\r'))
                else value
                for value in row
            ])
        slug = request.env['ir.http']._slugify(poll.name) or 'poll'
        filename = f'{slug}-{content}-{fields.Date.context_today(poll)}.csv'
        return request.make_response(output.getvalue().encode('utf-8-sig'), headers=[
            ('Content-Type', 'text/csv; charset=utf-8'),
            ('Content-Disposition', content_disposition(filename)),
        ])
