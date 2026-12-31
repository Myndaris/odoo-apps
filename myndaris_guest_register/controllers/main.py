import base64
import binascii
import io
from urllib.parse import quote

from PIL import Image, UnidentifiedImageError

from odoo import _, fields, http
from odoo.http import request
from odoo.http.stream import content_disposition
from odoo.tools import BinaryBytes, remove_accents

FIELD_MAX_LENGTH = {
    'first_name': 60,
    'surname1': 60,
    'surname2': 60,
    'document_number': 24,
    'support_number': 16,
    'street': 120,
    'zip': 12,
    'city': 60,
    'phone': 25,
    'mobile': 25,
    'email': 254,
}
SELECTION_FIELDS = ('sex', 'document_type', 'relationship')
COUNTRY_FIELDS = ('nationality_id', 'country_id')
# Data copied from the first traveller to make the form shorter for the others.
SHARED_FIELDS = ('street', 'zip', 'city', 'country_id', 'mobile', 'email')

SIGNATURE_PREFIX = 'data:image/png;base64,'
SIGNATURE_MAX_LENGTH = 400_000
SIGNATURE_MAX_SIZE = (2400, 1200)


class GuestRegister(http.Controller):

    # === GUEST FORM === #

    @http.route(
        '/guest-register/<string:token>', type='http', auth='public', methods=['GET'], website=True,
        sitemap=False)
    def guest_overview(self, token, **kwargs):
        """List of travellers of the stay, or the thank-you page once the form has been sent."""
        stay = self._get_stay(token)
        if not stay:
            return self._render_invalid()
        return self._render_overview(stay)

    @http.route([
        '/guest-register/<string:token>/traveller',
        '/guest-register/<string:token>/traveller/<int:traveller_id>',
    ], type='http', auth='public', methods=['GET', 'POST'], website=True, sitemap=False)
    def guest_traveller(self, token, traveller_id=None, **post):
        """Data of one traveller."""
        stay = self._get_stay(token)
        if not stay:
            return self._render_invalid()
        traveller = self._get_traveller(stay, traveller_id)
        if stay.state != 'waiting' or not (traveller if traveller_id else stay._can_add_traveller()):
            return request.redirect(self._get_url(stay))
        if request.httprequest.method != 'POST':
            return self._render_traveller(stay, traveller, self._get_form_values(stay, traveller))

        values = self._clean_values(stay, traveller, post)
        draft = traveller.new({**values, 'stay_id': stay.id})
        missing, errors = draft._get_problems(others=stay.traveller_ids - traveller)
        errors = {**{field: _("Please fill in this field.") for field in missing}, **errors}
        if errors:
            # Show what the guest wrote, not the text after correcting it.
            typed = {field: post.get(field) for field in FIELD_MAX_LENGTH if field in post}
            return self._render_traveller(stay, traveller, {**values, **typed}, errors)
        if traveller:
            traveller.write(values)
        else:
            traveller = traveller.create({
                **values, 'stay_id': stay.id, 'sequence': 10 * (len(stay.traveller_ids) + 1)})
        if traveller.signature_state == 'missing':
            return request.redirect(self._get_url(stay, f'/traveller/{traveller.id}/sign'))
        return request.redirect(self._get_url(stay))

    @http.route(
        '/guest-register/<string:token>/traveller/<int:traveller_id>/sign', type='http', auth='public',
        methods=['GET', 'POST'], website=True, sitemap=False)
    def guest_sign(self, token, traveller_id, signature=None, **post):
        """Signature on the screen."""
        stay = self._get_stay(token)
        if not stay:
            return self._render_invalid()
        traveller = self._get_traveller(stay, traveller_id)
        # Until the form is sent, a signature that went wrong can be repeated.
        allowed = {'waiting': ('missing', 'signed'), 'review': ('missing',)}.get(stay.state, ())
        if traveller.signature_state not in allowed:
            return request.redirect(self._get_url(stay))
        error = None
        if request.httprequest.method == 'POST':
            image = self._read_signature(signature)
            if image:
                traveller.signature = BinaryBytes(image)
                return request.redirect(self._get_url(stay))
            error = _("Please sign inside the box.")
        return self._render('myndaris_guest_register.guest_sign', stay, {
            'traveller': traveller, 'error': error})

    @http.route(
        '/guest-register/<string:token>/traveller/<int:traveller_id>/remove', type='http',
        auth='public', methods=['POST'], website=True, sitemap=False)
    def guest_remove(self, token, traveller_id, **post):
        stay = self._get_stay(token)
        if not stay:
            return self._render_invalid()
        if stay.state == 'waiting':
            self._get_traveller(stay, traveller_id).unlink()
        return request.redirect(self._get_url(stay))

    @http.route(
        '/guest-register/<string:token>/send', type='http', auth='public', methods=['POST'],
        website=True, sitemap=False)
    def guest_send(self, token, fewer=None, **post):
        """The guest has finished: the host can check the data."""
        stay = self._get_stay(token)
        if not stay:
            return self._render_invalid()
        if stay.state != 'waiting':
            return request.redirect(self._get_url(stay))
        travellers = stay.traveller_ids
        error = None
        if not travellers or any(any(traveller._get_problems()) for traveller in travellers):
            error = _("Some data is missing. Complete the travellers marked below.")
        elif not stay.property_id.allow_late_signature and any(
                traveller.signature_state == 'missing' for traveller in travellers):
            error = _("Some signatures are missing. Everyone over fourteen has to sign.")
        elif len(travellers) < stay.guest_count and not fewer:
            error = _("Add the other travellers, or tick the box to confirm that nobody else is coming.")
        if error:
            return self._render_overview(stay, error)
        stay._submit_form()
        return request.redirect(self._get_url(stay))

    # === REGISTER BOOK === #

    @http.route(
        '/myndaris_guest_register/book/<int:book_id>', type='http', auth='user', methods=['GET'],
        readonly=True)
    def guest_book(self, book_id, **kwargs):
        """Download the register book as CSV. Each manager only reads their own exports."""
        book = request.env['myndaris.guest.book'].browse(book_id).exists()
        if not request.env.user.has_group('myndaris_guest_register.group_manager') or not book:
            raise request.not_found()
        book.check_access('read')
        name = _("register-book")
        return request.make_response(book._get_csv(), headers=[
            ('Content-Type', 'text/csv; charset=utf-8'),
            ('Content-Disposition', content_disposition(f"{name}-{book.date_from}-{book.date_to}.csv")),
            ('Cache-Control', 'no-store'),
        ])

    # === HELPERS === #

    def _get_stay(self, token):
        # sudo: visitors have no access to the register. The long random token of the link proves that
        # the host has sent it to them, and everything below is limited to that stay.
        return request.env['myndaris.guest.stay'].sudo()._find_by_token(token)

    def _get_traveller(self, stay, traveller_id):
        return stay.traveller_ids.filtered(lambda traveller: traveller.id == traveller_id)

    def _get_url(self, stay, path=''):
        return f'/guest-register/{stay.access_token}{path}'

    def _get_languages(self, path):
        """Return the languages of the website with the address of the page in each one.

        The link goes through the route that remembers the chosen language: Odoo removes the prefix of
        the main language from any other link, and the page would stay in the current one.
        """
        return [{
            'code': language.code,
            'name': language.name.split('/').pop().strip(),
            'url': f"/website/lang/{language.url_code}?r={quote(f'/{language.url_code}{path}', safe='')}",
        } for language in request.env['res.lang']._get_frontend().values()]

    def _render(self, template, stay, values, path=None, status=200):
        """Return the page. ``path`` is its address when the current one cannot be opened with a link."""
        response = request.render(template, {
            'stay': stay,
            'guest_property': stay.property_id,
            'base_url': self._get_url(stay) if stay else '',
            'languages': self._get_languages(path or request.httprequest.path),
            **values,
        }, status=status)
        # The address of the page is private: keep it out of search engines, caches and other websites.
        response.headers.update({
            'Cache-Control': 'no-store',
            'Referrer-Policy': 'no-referrer',
            'X-Robots-Tag': 'noindex, nofollow',
            'X-Frame-Options': 'DENY',
        })
        return response

    def _render_invalid(self):
        """The same answer for a wrong, an expired and a cancelled link."""
        path = '/'.join(request.httprequest.path.split('/')[:3])
        return self._render(
            'myndaris_guest_register.guest_invalid', request.env['myndaris.guest.stay'].sudo(), {},
            path=path, status=404)

    def _render_overview(self, stay, error=None):
        if stay.state != 'waiting':
            return self._render('myndaris_guest_register.guest_thanks', stay, {
                'unsigned': stay.traveller_ids.filtered(
                    lambda traveller: traveller.signature_state == 'missing')
                if stay.state == 'review' else stay.traveller_ids.browse(),
            }, path=self._get_url(stay))
        rows = []
        for traveller in stay.traveller_ids:
            if any(traveller._get_problems()):
                state = 'incomplete'
            else:
                state = 'unsigned' if traveller.signature_state == 'missing' else 'complete'
            rows.append({'traveller': traveller, 'state': state})
        done = len([row for row in rows if row['state'] != 'incomplete'])
        total = max(stay.guest_count, len(rows))
        return self._render('myndaris_guest_register.guest_overview', stay, {
            'rows': rows,
            'empty_rows': range(len(rows) + 1, stay.guest_count + 1),
            'done': done,
            'total': total,
            'progress': round(100 * done / total),
            'can_add': stay._can_add_traveller(),
            'can_send': rows and done == len(rows),
            'error': error,
        }, path=self._get_url(stay))

    def _render_traveller(self, stay, traveller, values, errors=None):
        others = stay.traveller_ids - traveller
        Traveller = request.env['myndaris.guest.traveller']
        first = stay.traveller_ids[:1]
        return self._render('myndaris_guest_register.guest_traveller', stay, {
            'traveller': traveller,
            'number': (stay.traveller_ids.ids.index(traveller.id) if traveller else len(others)) + 1,
            'is_first': not first or first == traveller,
            'values': values,
            'errors': errors or {},
            'max_length': FIELD_MAX_LENGTH,
            'options': {
                field: Traveller._fields[field]._description_selection(request.env)
                for field in SELECTION_FIELDS
            },
            # sudo: visitors may not have access to the list of countries.
            'countries': request.env['res.country'].sudo().search([]).sorted(
                lambda country: remove_accents(country.name or '').lower()),
            'adults': others.filtered(lambda other: not other.is_minor),
            'needs_support': stay.property_id.activity_type == 'professional',
            'checkin_day': stay.property_id._to_local(stay.checkin).date(),
            'today': fields.Date.today(),
        })

    def _get_form_values(self, stay, traveller):
        """Return the values to show in the form: the saved ones or, for a new traveller, the address
        and the contact details of the first one."""
        if traveller:
            names = [*FIELD_MAX_LENGTH, *SELECTION_FIELDS, *COUNTRY_FIELDS, 'guardian_id', 'birth_date']
            source = traveller
        else:
            names = SHARED_FIELDS
            source = stay.traveller_ids[:1]
        return {
            name: source[name].id if name.endswith('_id') else source[name] or ''
            for name in names
        }

    def _clean_values(self, stay, traveller, post):
        """Return only the expected fields, with values that can be stored."""
        values = {}
        for field, max_length in FIELD_MAX_LENGTH.items():
            value = post.get(field)
            value = " ".join(value.replace('\x00', '').split()) if isinstance(value, str) else ''
            values[field] = value[:max_length] or False
        values = traveller._normalize_codes(values)
        for field in SELECTION_FIELDS:
            options = dict(traveller._fields[field]._description_selection(request.env))
            values[field] = post.get(field) if post.get(field) in options else False
        # sudo: visitors may not have access to the list of countries.
        countries = request.env['res.country'].sudo()
        for field in COUNTRY_FIELDS:
            values[field] = countries.browse(self._to_id(post.get(field))).exists().id
        guardian = self._get_traveller(stay, self._to_id(post.get('guardian_id'))) - traveller
        values['guardian_id'] = guardian.id
        try:
            values['birth_date'] = fields.Date.to_date(post.get('birth_date') or False) or False
        except ValueError:
            values['birth_date'] = False

        # Data that does not apply is not kept.
        if values['document_type'] not in ('dni', 'tie') or stay.property_id.activity_type != 'professional':
            values['support_number'] = False
        if values['document_type'] == 'none':
            values['document_number'] = False
        if not traveller.new({'birth_date': values['birth_date'], 'stay_id': stay.id}).is_minor:
            values['relationship'] = values['guardian_id'] = False
        return values

    def _to_id(self, text):
        return int(text) if isinstance(text, str) and text.isdecimal() and len(text) < 10 else 0

    def _read_signature(self, text):
        """Return the signature as a small PNG with a white background, or ``None`` if it is not valid.

        The image is always drawn again, so nothing else that the file may contain is stored.
        """
        if not isinstance(text, str) or not text.startswith(SIGNATURE_PREFIX) \
                or len(text) > SIGNATURE_MAX_LENGTH:
            return None
        try:
            data = base64.b64decode(text[len(SIGNATURE_PREFIX):], validate=True)
            image = Image.open(io.BytesIO(data), formats=['PNG'])
            if image.width > SIGNATURE_MAX_SIZE[0] or image.height > SIGNATURE_MAX_SIZE[1]:
                return None
            image = image.convert('RGBA')
        except (binascii.Error, UnidentifiedImageError, OSError, SyntaxError, ValueError):
            return None
        page = Image.new('RGBA', image.size, 'white')
        page.alpha_composite(image)
        page = page.convert('L')
        if page.getextrema()[0] > 128:
            return None  # nothing drawn
        page.thumbnail((600, 300))
        output = io.BytesIO()
        page.save(output, 'PNG', optimize=True)
        return output.getvalue()
