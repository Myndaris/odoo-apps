import csv
import io
import ipaddress
import threading
import time
from urllib.parse import quote

from odoo import _, fields, http
from odoo.http import request
from odoo.http.stream import content_disposition
from odoo.tools import email_normalize, format_date
from odoo.tools.misc import get_lang
from odoo.tools.translate import LazyTranslate

_lt = LazyTranslate(__name__)

PETITIONS_PER_PAGE = 12
FIELD_MAX_LENGTH = {'name': 80, 'email': 254, 'city': 60, 'comment': 500}
# A name or a city with more digits has a phone number. Some people write the postcode next to the city.
MAX_DIGITS = {'name': 4, 'city': 6}

# The form is public: limit how many signatures can be sent per hour from the same internet address. It is a high
# number because an office, a school or a mobile network share one.
MAX_PER_VISITOR_HOUR = 40
# Times of the last signatures by database and internet address. They are only kept in the memory of the server
# process, during one hour: the addresses are never stored.
_recent_signatures = {}
_recent_signatures_lock = threading.Lock()


class Petitions(http.Controller):

    # === PETITIONS === #

    def _sitemap_petitions(env, rule, qs):  # noqa: B902 - Odoo calls it without a controller
        # sudo: the rules of the visitors are already in the domain.
        petitions = env['myndaris.petition'].sudo().search(
            env.website._get_myndaris_petitions_domain())
        pages = [{'loc': '/petitions'}] if petitions else []
        pages += [{'loc': petition.website_url, 'lastmod': petition.write_date.date()} for petition in petitions]
        for page in pages:
            if not qs or qs.lower() in page['loc'].lower():
                yield page

    @http.route(['/petitions', '/petitions/page/<int:page>'], type='http', auth='public', website=True, readonly=True,
                sitemap=_sitemap_petitions, list_as_website_content=_lt("Petitions"))
    def myndaris_petitions(self, page=1, status='', **kwargs):
        website = request.env.website
        Petition = request.env['myndaris.petition']
        is_editor = Petition.has_access('write')
        visible = self._get_visible_domain(website, is_editor)
        states = dict(Petition._fields['state']._description_selection(request.env))
        used_states = [state for state in states if Petition.search_count([*visible, ('state', '=', state)], limit=1)]
        status = status if status in used_states else ''
        domain = [*visible, ('state', '=', status)] if status else visible
        total = Petition.search_count(domain)
        pager = website.pager(
            url='/petitions', total=total, page=page, step=PETITIONS_PER_PAGE,
            url_args={'status': status} if status else {})
        return request.render('myndaris_petition.petitions', {
            'additional_title': _("Petitions"),
            # Without closing date, they are still open: the database puts them first.
            'petitions': Petition.search(
                domain, limit=PETITIONS_PER_PAGE, offset=pager['offset'], order='closed_on desc, sequence, id desc'),
            'statuses': [(state, states[state]) for state in used_states] if len(used_states) > 1 else [],
            'status': status,
            'pager': pager,
            'is_petition_editor': is_editor,
        })

    @http.route('/petitions/<model("myndaris.petition"):petition>', type='http', auth='public', website=True,
                readonly=True, sitemap=False)
    def myndaris_petition(self, petition, **kwargs):
        self._check_visible(petition)
        return self._render_petition(petition)

    @http.route('/petitions/<model("myndaris.petition"):petition>/sign', type='http', auth='public', website=True,
                methods=['GET', 'POST'], sitemap=False)
    def myndaris_petition_sign(self, petition, **post):
        self._check_visible(petition)
        if request.httprequest.method != 'POST' or petition._get_public_state() != 'open':
            return request.redirect(petition.website_url)
        values, errors = self._validate(petition, post)
        if not post.get('consent'):
            errors['consent'] = _("Please tick this box to sign.")
        if not errors and not post.get('myndaris_petition_extra'):
            website = request.env.website
            if self._is_visitor_limit_reached() or website._is_myndaris_petition_limit_reached():
                errors['common'] = _(
                    "We are receiving many signatures at this moment. Please try again in one hour.")
            else:
                # sudo: visitors have no access to the signatures.
                request.env['myndaris.petition.signature'].sudo()._create_signature(
                    petition, website, values)
        if errors:
            return self._render_petition(petition, values, errors, post)
        # The robots that fill in the hidden field are told the same as everybody.
        request.session['myndaris_petition_email'] = values['email']
        return request.redirect(f'{petition.website_url}/check-email')

    @http.route('/petitions/<model("myndaris.petition"):petition>/check-email', type='http', auth='public',
                website=True, sitemap=False)
    def myndaris_petition_check_email(self, petition, **kwargs):
        self._check_visible(petition)
        email = request.session.get('myndaris_petition_email')
        if not email:
            return request.redirect(petition.website_url)
        return self._render_private('myndaris_petition.petition_check_email', {
            'additional_title': _("Confirm your signature"),
            'petition': petition,
            'email': email,
        })

    # === SIGNATURE OF THE VISITOR === #

    @http.route('/petitions/signature/<int:signature_id>', type='http', auth='public', website=True, methods=['GET'],
                sitemap=False)
    def myndaris_petition_signature(self, signature_id, token=None, saved=None, **kwargs):
        """ Page of the links in the emails. Nothing changes only by opening it, because some mail programs open the
        links to check them. The secret is not left in the address of the page. """
        if token:
            # sudo: visitors have no access to the signatures. The secret proves whose it is.
            signature = request.env['myndaris.petition.signature'].sudo().browse(signature_id).exists()
            if signature and signature._is_token_valid(token):
                self._remember_signature(signature)
            return request.redirect(f'/petitions/signature/{signature_id}')
        signature = self._get_own_signature(signature_id)
        if not signature:
            return self._render_private('myndaris_petition.petition_link_expired', {
                'additional_title': _("This link does not work"),
            }, status=404)
        return self._render_signature(signature, is_saved=bool(saved))

    @http.route('/petitions/signature/<int:signature_id>/confirm', type='http', auth='public', website=True,
                methods=['POST'], sitemap=False)
    def myndaris_petition_signature_confirm(self, signature_id, **post):
        signature = self._get_own_signature(signature_id)
        if signature.state == 'pending' and signature.petition_id._get_public_state() == 'open':
            values, errors = self._validate(signature.petition_id, {**post, 'email': signature.email})
            if errors:
                return self._render_signature(signature, values, errors)
            del values['email']
            signature = signature._confirm(values)
            self._remember_signature(signature)
        return request.redirect(f'/petitions/signature/{signature.id or signature_id}')

    @http.route('/petitions/signature/<int:signature_id>/save', type='http', auth='public', website=True,
                methods=['POST'], sitemap=False)
    def myndaris_petition_signature_save(self, signature_id, **post):
        signature = self._get_own_signature(signature_id)
        if signature.state == 'confirmed':
            public_values = self._get_public_values(signature.petition_id, post)
            signature.write({
                **public_values,
                'show_comment': signature.show_comment and public_values['is_public'],
                'wants_news': bool(post.get('wants_news')),
            })
        return request.redirect(f'/petitions/signature/{signature_id}?saved=1')

    @http.route('/petitions/signature/<int:signature_id>/withdraw', type='http', auth='public', website=True,
                methods=['POST'], sitemap=False)
    def myndaris_petition_signature_withdraw(self, signature_id, **post):
        signature = self._get_own_signature(signature_id)
        if not signature:
            return request.redirect(f'/petitions/signature/{signature_id}')
        petition = signature.petition_id
        signature.unlink()
        return self._render_private('myndaris_petition.petition_withdrawn', {
            'additional_title': _("Signature withdrawn"),
            'petition': petition,
        })

    # === EXPORT === #

    @http.route('/petitions/<int:petition_id>/signatures.csv', type='http', auth='user', readonly=True)
    def myndaris_petition_export(self, petition_id):
        """ List of the signatures to hand it in. It does not have the email addresses, which the person or body that
        receives the petition does not need. """
        petition = request.env['myndaris.petition'].browse(petition_id).exists()
        Signature = request.env['myndaris.petition.signature']
        if not petition or not petition.has_access('read') or not Signature.has_access('read'):
            raise request.not_found()
        signatures = Signature.search(
            [('petition_id', '=', petition.id), ('state', '=', 'confirmed')], order='date_confirmed, id')
        output = io.StringIO()
        # Excel expects semicolons in the languages that write decimals with a comma.
        writer = csv.writer(output, delimiter=';' if get_lang(request.env).decimal_point == ',' else ',')
        writer.writerow([_("No."), _("Name"), _("City"), _("Comment"), _("Signed on")])
        for number, signature in enumerate(signatures, start=1):
            texts = [signature.display_name, signature.city or '', signature.comment or '']
            date = fields.Datetime.context_timestamp(signature, signature.date_confirmed).date()
            # Spreadsheets take the texts that start with these characters as formulas.
            writer.writerow([number, *(f"'{text}" if text.startswith(('=', '+', '-', '@', '\t', '\r')) else text
                                       for text in texts), date.isoformat()])
        slug = request.env['ir.http']._slugify(petition.name) or 'petition'
        return request.make_response(output.getvalue().encode('utf-8-sig'), headers=[
            ('Content-Type', 'text/csv; charset=utf-8'),
            ('Content-Disposition', content_disposition(f'{slug}-{fields.Date.context_today(petition)}.csv')),
        ])

    # === HELPERS === #

    def _get_visible_domain(self, website, is_editor):
        """ Visitors see the published petitions of the website, and its editors also see the others. """
        if is_editor:
            return [('website_id', 'in', (False, website.id))]
        return website._get_myndaris_petitions_domain()

    def _check_visible(self, petition):
        domain = self._get_visible_domain(request.env.website, petition.has_access('write'))
        if not petition.filtered_domain(domain):
            raise request.not_found()

    def _render_petition(self, petition, values=None, errors=None, post=None):
        user = request.env.user
        if values is None:
            # sudo: visitors with an account can only read a part of their own data.
            partner = user.partner_id.sudo()
            values = {} if user._is_public() else {'name': partner.name, 'email': partner.email, 'city': partner.city}
        state = petition._get_public_state()
        date_close = petition.closed_on or petition.date_close
        return request.render('myndaris_petition.petition', {
            'main_object': petition,
            'petition': petition,
            'state': state,
            'date_close': date_close and format_date(request.env, date_close, date_format='long'),
            'days_left': petition._get_days_left() if state == 'open' else None,
            'values': values,
            'errors': errors or {},
            'has_consent': bool(post and post.get('consent')),
            'organizer': petition._get_organizer(request.env.website),
            'news': petition.news_ids.filtered('is_published'),
            'signers': petition._get_signers(),
            'comments': petition._get_signers([('show_comment', '=', True), ('comment', '!=', False)], limit=6),
            'share_links': self._get_share_links(petition, petition.name),
            'petition_url': self._get_absolute_url(petition),
            'is_petition_editor': petition.has_access('write'),
        })

    def _render_signature(self, signature, values=None, errors=None, is_saved=False):
        petition = signature.petition_id
        if values is None:
            values = {name: signature[name] for name in (
                'name', 'city', 'comment', 'is_public', 'public_name_mode', 'wants_news')}
        return self._render_private('myndaris_petition.petition_signature', {
            'additional_title': _("Your signature"),
            'signature': signature,
            'petition': petition,
            'state': petition._get_public_state(),
            'values': values,
            'errors': errors or {},
            'is_saved': is_saved,
            'organizer': petition._get_organizer(request.env.website),
            'share_links': self._get_share_links(
                petition, _("I have just signed this petition: %s", petition.name)),
            'petition_url': self._get_absolute_url(petition),
        })

    def _render_private(self, template, values, status=200):
        """ Render a page that is only for one visitor. """
        response = request.render(template, values)
        response.status_code = status
        response.headers['X-Robots-Tag'] = 'noindex'
        response.headers['Cache-Control'] = 'no-store'
        return response

    def _get_absolute_url(self, petition):
        return request.env['ir.http']._url_localized(
            url=petition.website_url, lang_code=request.lang.code, canonical_domain=request.env.website.get_base_url())

    def _get_share_links(self, petition, text):
        """ Return plain links: nothing of these services is loaded in the page. """
        text, address = quote(text, safe=''), quote(self._get_absolute_url(petition), safe='')
        return [
            ('oi_whatsapp', "WhatsApp", f'https://wa.me/?text={text}%20{address}'),
            ('oi_facebook', "Facebook", f'https://www.facebook.com/sharer/sharer.php?u={address}'),
            ('oi_x', "X", f'https://twitter.com/intent/tweet?text={text}&url={address}'),
            ('oi_linkedin', "LinkedIn", f'https://www.linkedin.com/sharing/share-offsite/?url={address}'),
            ('mail', _("Email"), f'mailto:?subject={text}&body={address}'),
        ]

    def _validate(self, petition, post):
        """ Check what the visitor has written.

        :return: the values of the signature and the error messages by field name
        :rtype: tuple(dict, dict)
        """
        values, errors = {}, {}
        for name, max_length in FIELD_MAX_LENGTH.items():
            value = post.get(name)
            value = value.replace('\x00', '') if isinstance(value, str) else ''
            values[name] = (value if name == 'comment' else ' '.join(value.split())).strip()[:max_length]
        if petition.city_mode == 'hidden':
            values['city'] = ''
        if not petition.ask_comment:
            values['comment'] = ''
        values.update(self._get_public_values(petition, post))
        values['wants_news'] = bool(post.get('wants_news'))

        if len(values['name']) < 2:
            errors['name'] = _("Please write your name.")
        elif self._has_contact_data(values, 'name'):
            errors['name'] = _("Please write only your name, without web addresses, email addresses or phone numbers.")
        email = email_normalize(values['email'])
        if email:
            values['email'] = email
        else:
            errors['email'] = _("Please write a valid email address.")
        if petition.city_mode == 'required' and not values['city']:
            errors['city'] = _("Please write your city.")
        elif self._has_contact_data(values, 'city'):
            errors['city'] = _("Please write only your city, without web addresses, email addresses or phone numbers.")
        return values, errors

    def _has_contact_data(self, values, name):
        """ The name and the city are published without review: nobody can use them to advertise. """
        text = values[name].lower()
        return any(part in text for part in ('://', 'www.', '@')) or sum(c.isdigit() for c in text) > MAX_DIGITS[name]

    def _get_public_values(self, petition, post):
        """ Return how the signer agrees to appear on the page.

        The value of the box says which name was next to it, so a change of the petition never shows more than that.
        """
        agreed = petition.signer_display != 'none' and post.get('is_public')
        mode = 'full' if agreed == 'full' else 'initial'
        return {'is_public': bool(agreed), 'public_name_mode': mode if agreed else False}

    def _remember_signature(self, signature):
        """ Let this browser see and change the signature. """
        ids = request.session.get('myndaris_petition_signatures', [])
        request.session['myndaris_petition_signatures'] = [*(i for i in ids if i != signature.id), signature.id][-20:]

    def _get_own_signature(self, signature_id):
        """ Return the signature, sudoed, if this browser has opened the link of its email. """
        # sudo: visitors have no access to the signatures.
        Signature = request.env['myndaris.petition.signature'].sudo()
        if signature_id not in request.session.get('myndaris_petition_signatures', []):
            return Signature
        # Without address, the personal data has been deleted and nobody can prove whose the signature was.
        return Signature.search([('id', '=', signature_id), ('email', '!=', False)])

    def _get_visitor_address(self):
        """ Return the internet address of the visitor.

        If Odoo is behind a web server without the option `proxy_mode`, all the visitors seem to come from the
        address of that server: there is no limit then, because a few visitors would use it up for everybody.
        """
        address = request.httprequest.remote_addr
        client = request.httprequest.headers.get('X-Forwarded-For', '').rpartition(',')[2].strip()
        try:
            if client and client != address and ipaddress.ip_address(address).is_private:
                return False
        except ValueError:
            return False
        return address

    def _is_visitor_limit_reached(self):
        """ Count a signature of the visitor, unless they have already sent too many in the last hour. """
        address = self._get_visitor_address()
        if not address:
            return False
        key = (request.env.cr.dbname, address)
        now = time.monotonic()
        with _recent_signatures_lock:
            for other_key, times in list(_recent_signatures.items()):
                if times[-1] <= now - 3600:
                    del _recent_signatures[other_key]
            times = [t for t in _recent_signatures.get(key, ()) if t > now - 3600]
            if len(times) >= MAX_PER_VISITOR_HOUR:
                return True
            _recent_signatures[key] = [*times, now]
        return False
