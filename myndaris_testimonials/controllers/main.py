import ipaddress
import re
import threading
import time

from odoo import SUPERUSER_ID, _, http
from odoo.exceptions import UserError
from odoo.http import request
from odoo.tools import email_normalize
from odoo.tools.translate import LazyTranslate

from ..models.website import ORDERS
from .photo import MAX_PHOTO_SIZE, clean_photo

_lt = LazyTranslate(__name__)

TESTIMONIALS_PER_PAGE = 12
DESIGNS = ('cards', 'wall', 'slider', 'quote', 'badge')
MAX_IN_BLOCK = 24
MAX_ID = 2 ** 31 - 1
FIELD_MAX_LENGTH = {'name': 80, 'role': 80, 'organization': 80, 'text': 3000}
MIN_TEXT_LENGTH = 15
CAPTCHA_ACTION = 'myndaris_testimonial'
LINK_MODELS = {'request': 'myndaris.testimonial.request', 'testimonial': 'myndaris.testimonial'}

# Testimonials and changes that can be sent per hour from the same internet address.
MAX_PER_VISITOR_HOUR = 20
# Times that the same address can try it, also with mistakes.
MAX_TRIES_PER_VISITOR_HOUR = 60
# Times of the last ones by database, internet address and kind. They are only kept in the memory of the server process,
# during one hour: the addresses are never stored.
_recent_visitors = {}
_recent_visitors_lock = threading.Lock()


class Testimonials(http.Controller):

    # === TESTIMONIALS === #

    def _sitemap_testimonials(env, rule, qs):  # noqa: B902 - Odoo calls it without a controller
        if env['website'].get_current_website()._get_myndaris_testimonials(limit=1) and (
                not qs or qs.lower() in '/testimonials'):
            yield {'loc': '/testimonials'}

    @http.route(['/testimonials', '/testimonials/page/<int:page>'], type='http', auth='public', website=True,
                readonly=True, sitemap=_sitemap_testimonials, list_as_website_content=_lt("Testimonials"))
    def myndaris_testimonials(self, page=1, tag='', stars='', order='', **kwargs):
        website = request.website
        domain = website._get_myndaris_testimonials_domain()
        # sudo: visitors have no access to the testimonials, and only the names of the tags are shown.
        Testimonial = request.env['myndaris.testimonial'].sudo()
        tags = Testimonial._read_group(domain, ['tag_ids'], ['__count'])
        tags = sorted(((tag_, count) for tag_, count in tags if tag_), key=lambda item: (item[0].sequence, item[0].name))
        tag_id = next((tag_.id for tag_, _count in tags if str(tag_.id) == tag), False)
        rating = stars if stars in ('1', '2', '3', '4', '5') else False
        order = order if order in ORDERS else 'chosen'
        url_args = {name: value for name, value in (
            ('tag', tag_id), ('stars', rating), ('order', order if order != 'chosen' else '')) if value}
        tag_ids = [tag_id] if tag_id else []
        total = Testimonial.search_count(website._get_myndaris_testimonials_domain(tag_ids, rating))
        pager = website.pager(
            url='/testimonials', total=total, page=page, step=TESTIMONIALS_PER_PAGE, url_args=url_args)
        testimonials = website._get_myndaris_testimonials(
            tag_ids, rating, order, limit=TESTIMONIALS_PER_PAGE, offset=pager['offset'])
        return request.render('myndaris_testimonials.testimonials', {
            'additional_title': _("Testimonials"),
            'items': testimonials._get_public_values(),
            'stats': website._get_myndaris_testimonial_stats(),
            'tags': [(tag_.id, tag_.name, count) for tag_, count in tags],
            'tag_id': tag_id,
            'rating': rating,
            'order': order,
            'total': total,
            'pager': pager,
            'get_url': lambda **changes: self._get_list_url({**url_args, **changes}),
            'is_testimonial_manager': self._is_manager(),
        })

    @http.route('/testimonials/block', type='http', auth='public', website=True, readonly=True, sitemap=False,
                multilang=False, methods=['GET'])
    def myndaris_testimonials_block(self, design='', tags='', limit='', order='', **kwargs):
        """ Return the content of the block of the website editor. """
        website = request.website
        tag_ids = [int(tag) for tag in tags.split(',')[:20] if tag.isdecimal() and tag.isascii() and int(tag) <= MAX_ID]
        design = design if design in DESIGNS else DESIGNS[0]
        limit = int(limit) if limit.isdecimal() and limit.isascii() and len(limit) < 4 else 6
        limit = {'quote': 1, 'badge': 0}.get(design, max(1, min(limit, MAX_IN_BLOCK)))
        testimonials = request.env['myndaris.testimonial']
        if limit:
            testimonials = website._get_myndaris_testimonials(tag_ids, order=order, limit=limit)
        stats = website._get_myndaris_testimonial_stats()
        is_empty = not (testimonials if limit else stats['published'])
        return request.render('myndaris_testimonials.testimonials_block', {
            'design': design,
            'items': testimonials._get_public_values(),
            'stats': stats,
            'is_empty': is_empty,
            # The visitors do not see anything when there is nothing to show.
            'show_help': is_empty and (self._is_manager() or request.env.user.has_group(
                'website.group_website_restricted_editor')),
        }, headers={'X-Robots-Tag': 'noindex'})

    @http.route('/testimonials/<int:testimonial_id>/photo', type='http', auth='public', website=True, readonly=True,
                sitemap=False, multilang=False, methods=['GET'])
    def myndaris_testimonial_photo(self, testimonial_id, **kwargs):
        if testimonial_id > MAX_ID:
            raise request.not_found()
        # sudo: visitors have no access to the testimonials. It has to be published with its photo, or be their own.
        testimonial = request.env['myndaris.testimonial'].sudo().browse(testimonial_id).exists()
        is_public = testimonial.can_use_photo and testimonial.filtered_domain(
            request.website._get_myndaris_testimonials_domain())
        is_own = testimonial and (
            self._is_remembered(testimonial) or testimonial.request_id and self._is_remembered(testimonial.request_id))
        if not testimonial.photo or not (is_public or is_own):
            raise request.not_found()
        stream = request.env['ir.binary']._get_image_stream_from(testimonial, 'photo')
        # Only one hour: if the person withdraws it, the browsers do not go on showing it.
        response = stream.get_response(max_age=3600 if is_public else 0)
        return response

    # === OPEN FORM === #

    @http.route('/testimonials/write', type='http', auth='public', website=True, methods=['GET', 'POST'],
                sitemap=False)
    def myndaris_testimonial_write(self, **post):
        website = request.website
        if not website.myndaris_testimonial_open_form:
            return request.redirect('/testimonials')
        if request.httprequest.method != 'POST':
            return self._render_form()
        if post.get('myndaris_testimonial_extra'):
            # The robots that fill in the hidden field go to the list, without any message.
            return request.redirect('/testimonials')
        limit_error = _("We are receiving many testimonials at this moment. Please try again in one hour.")
        if (self._is_visitor_limit_reached('tries', MAX_TRIES_PER_VISITOR_HOUR)
                or website._is_myndaris_testimonial_limit_reached()):
            error = limit_error
        else:
            error = self._check_captcha()
        values, errors = self._validate(post, website.company_id, error=error, is_open=True)
        if not errors and self._is_visitor_limit_reached('sent', MAX_PER_VISITOR_HOUR):
            errors['common'] = limit_error
        if errors:
            return self._render_form(values, errors)
        # sudo: visitors have no access to the testimonials.
        testimonial = request.env['myndaris.testimonial'].sudo()._create_from_person(values, website)
        self._remember(testimonial)
        return request.redirect(f'{testimonial._get_private_path()}?saved=1')

    # === PRIVATE LINK === #

    @http.route('/testimonials/<any(request, testimonial):kind>/<int:record_id>', type='http', auth='public',
                website=True, methods=['GET'], sitemap=False)
    def myndaris_testimonial_private(self, kind, record_id, token=None, decline=None, saved=None, **kwargs):
        """ Page of the private links. Nothing changes only by opening it, because some mail programs open the links to
        check them. The secret is not left in the address of the page. """
        if token:
            record = self._browse_link(kind, record_id)
            if record and record._is_token_valid(token):
                self._remember(record)
            return request.redirect(
                f'/testimonials/{kind}/{record_id}' + ('?decline=1' if decline else ''))
        ask, testimonial = self._get_own(kind, record_id)
        if not ask and not testimonial:
            return self._render_expired()
        if decline and ask:
            return self._render_private('myndaris_testimonials.testimonial_decline', {
                'additional_title': _("Do not ask me again"),
                'ask': ask,
            })
        return self._render_form(ask=ask, testimonial=testimonial, is_saved=bool(saved))

    @http.route('/testimonials/<any(request, testimonial):kind>/<int:record_id>/save', type='http', auth='public',
                website=True, methods=['POST'], sitemap=False)
    def myndaris_testimonial_save(self, kind, record_id, **post):
        ask, testimonial = self._get_own(kind, record_id)
        if not ask and not testimonial:
            return self._render_expired()
        limit_error = _("You have sent many changes. Please try again in one hour.")
        error = limit_error if self._is_visitor_limit_reached('tries', MAX_TRIES_PER_VISITOR_HOUR) else None
        values, errors = self._validate(post, (ask or testimonial).company_id, testimonial=testimonial, error=error)
        if not errors and self._is_visitor_limit_reached('sent', MAX_PER_VISITOR_HOUR):
            errors['common'] = limit_error
        if errors:
            return self._render_form(values, errors, ask=ask, testimonial=testimonial)
        if testimonial:
            testimonial._update_from_person(values)
        else:
            testimonial._create_from_person(values, request.website, ask)
        return request.redirect(f'/testimonials/{kind}/{record_id}?saved=1')

    @http.route('/testimonials/<any(request, testimonial):kind>/<int:record_id>/withdraw', type='http', auth='public',
                website=True, methods=['POST'], sitemap=False)
    def myndaris_testimonial_withdraw(self, kind, record_id, **post):
        testimonial = self._get_own(kind, record_id)[1]
        if testimonial and testimonial.state != 'withdrawn':
            testimonial._withdraw()
            testimonial._message_log(body=_("The person has withdrawn the testimonial on the website."))
        return request.redirect(f'/testimonials/{kind}/{record_id}')

    @http.route('/testimonials/request/<int:record_id>/decline', type='http', auth='public', website=True,
                methods=['POST'], sitemap=False)
    def myndaris_testimonial_decline(self, record_id, **post):
        ask = self._get_own('request', record_id)[0]
        if not ask:
            return self._render_expired()
        ask._decline()
        return self._render_private('myndaris_testimonials.testimonial_declined', {
            'additional_title': _("Do not ask me again"),
            'ask': ask,
        })

    # === HELPERS === #

    def _is_manager(self):
        return request.env.user.has_group('myndaris_testimonials.group_testimonial_manager')

    def _get_list_url(self, args):
        query = '&'.join(f'{name}={value}' for name, value in args.items() if value)
        return '/testimonials' + (f'?{query}' if query else '')

    def _browse_link(self, kind, record_id):
        if record_id > MAX_ID:
            return None
        # Visitors have no access to these records: the secret of the link proves whose they are. As the superuser, so
        # that the name of a visitor with an account does not stay in the history of the record.
        return request.env[LINK_MODELS[kind]].with_user(SUPERUSER_ID).browse(record_id).exists()

    def _remember(self, record):
        """ Let this browser see and change the record. """
        keys = request.session.get('myndaris_testimonials', [])
        key = f'{record._link_kind}-{record.id}'
        request.session['myndaris_testimonials'] = [*(other for other in keys if other != key), key][-20:]

    def _is_remembered(self, record):
        return f'{record._link_kind}-{record.id}' in request.session.get('myndaris_testimonials', [])

    def _get_own(self, kind, record_id):
        """ Return the request and the testimonial of a link that this browser has opened. """
        record = self._browse_link(kind, record_id)
        nothing = request.env['myndaris.testimonial.request'].sudo(), request.env['myndaris.testimonial'].sudo()
        if not record or not self._is_remembered(record):
            return nothing
        return (record, record.testimonial_ids) if kind == 'request' else (nothing[0], record)

    def _get_permissions(self, company):
        """ Return the exact sentences that the person accepts. They are saved with the testimonial. """
        return {
            'can_publish': _(
                "I agree that %s publishes my testimonial on its website, with the name, position and company that I "
                "have written.", company.name),
            'can_use_photo': _("I agree that my photo or logo is shown next to it."),
        }

    def _get_retention_text(self, months):
        """ Return what happens with the data of a testimonial that is not published. """
        if not months:
            return ''
        if months == 1:
            return _("If it is not published, the data is deleted after 1 month.")
        return _("If it is not published, the data is deleted after %s months.", months)

    def _get_kept_text(self, months):
        """ Return what is kept of a private request after withdrawing the testimonial. """
        if not months:
            return _("We only keep the request that we sent you, with your email, so that your link works.")
        if months == 1:
            return _("We only keep the request that we sent you, with your email, for 1 month, so that your link works.")
        return _(
            "We only keep the request that we sent you, with your email, for %s months, so that your link works.", months)

    def _render_form(self, values=None, errors=None, ask=None, testimonial=None, is_saved=False):
        website = request.website
        # The browser only remembers the link that it has opened.
        record = ask or testimonial
        company = record.company_id if record else website.company_id
        if values is None and testimonial and testimonial.state != 'withdrawn':
            values = {name: testimonial[name] for name in (
                'name', 'role', 'organization', 'rating', 'text', 'can_publish', 'can_use_photo')}
        elif values is None:
            partner = ask.partner_id if ask else request.env['res.partner']
            values = {
                'name': partner.name if not partner.is_company else '',
                'organization': partner.commercial_company_name,
                'role': partner.function,
            }
        hidden_reasons = dict(
            request.env['myndaris.testimonial']._fields['hidden_reason']._description_selection(request.env))
        return self._render_private('myndaris_testimonials.testimonial_form_page', {
            'additional_title': _("Your testimonial"),
            'ask': ask,
            'testimonial': testimonial,
            'state': testimonial.state if testimonial else None,
            'hidden_reason': testimonial and hidden_reasons.get(testimonial.hidden_reason),
            'action': f'{record._get_private_path()}' if record else None,
            'private_link': testimonial._get_private_link() if testimonial and not ask else None,
            'photo_url': testimonial._get_photo_url() if testimonial and testimonial.photo else None,
            'values': values,
            'errors': errors or {},
            'is_saved': is_saved,
            'permissions': self._get_permissions(company),
            'question': website._get_myndaris_testimonial_question(),
            'retention_text': self._get_retention_text(website.myndaris_testimonial_retention_months),
            'kept_text': self._get_kept_text(website.myndaris_testimonial_retention_months) if ask else '',
            'company_name': company.name,
            'captcha_action': None if record else CAPTCHA_ACTION,
            'max_length': FIELD_MAX_LENGTH,
            'max_photo_size': MAX_PHOTO_SIZE,
        })

    def _render_expired(self):
        return self._render_private('myndaris_testimonials.testimonial_link_expired', {
            'additional_title': _("This link does not work"),
        }, status=404)

    def _render_private(self, template, values, status=200):
        """ Render a page that is only for one visitor. """
        response = request.render(template, values)
        response.status_code = status
        response.headers['X-Robots-Tag'] = 'noindex'
        response.headers['Cache-Control'] = 'no-store'
        return response

    def _validate(self, post, company, testimonial=None, error=None, is_open=False):
        """ Check what the visitor has written. The photo goes last, and only if everything else is right, because it is
        the only check that costs the server time and memory.

        :param str error: a problem found before, such as the limit of testimonials
        :return: the values of the testimonial and the error messages by field name
        :rtype: tuple(dict, dict)
        """
        values, errors = {}, {'common': error} if error else {}
        for name, max_length in FIELD_MAX_LENGTH.items():
            value = post.get(name)
            value = value.replace('\x00', '') if isinstance(value, str) else ''
            if name == 'text':
                value = re.sub(r'\n{3,}', '\n\n', value.replace('\r\n', '\n'))
            else:
                value = ' '.join(value.split())
            values[name] = value.strip()[:max_length]
        values['rating'] = post.get('rating') if post.get('rating') in ('1', '2', '3', '4', '5') else '0'
        if len(values['name']) < 2:
            errors['name'] = _("Please write your name.")
        if len(values['text']) < MIN_TEXT_LENGTH:
            errors['text'] = _("Please write a little more: one or two sentences are enough.")
        if is_open and (post.get('email') or '').strip():
            values['email'] = email_normalize(post['email'].strip()[:254])
            if not values['email']:
                errors['email'] = _("Please write a valid email address, or leave it empty.")
                values['email'] = post['email'].strip()[:254]

        upload = post.get('photo') if getattr(post.get('photo'), 'filename', None) else None
        if not upload and post.get('remove_photo'):
            values['photo'] = False
        has_photo = bool(upload or 'photo' not in values and testimonial and testimonial.photo)
        permissions = self._get_permissions(company)
        values['can_publish'] = bool(post.get('can_publish'))
        values['can_use_photo'] = bool(post.get('can_use_photo')) and has_photo
        if has_photo and not values['can_use_photo']:
            errors['can_use_photo'] = _("Please allow us to use your photo or logo, or remove it.")
        values['permission_text'] = '\n'.join(text for name, text in permissions.items() if values[name])
        if upload and errors:
            # Browsers do not let us put the file again in the form.
            errors['photo'] = _("Please choose the photo or logo again.")
        elif upload:
            data = upload.read(MAX_PHOTO_SIZE + 1)
            if photo := clean_photo(data) if len(data) <= MAX_PHOTO_SIZE else None:
                values['photo'] = photo
            else:
                errors['photo'] = _("Please choose a JPG or PNG image of less than 5 MB and 25 megapixels.")
        return values, errors

    def _check_captcha(self):
        """ Return the message of the error, if the captcha of Odoo is active and has not been passed. """
        try:
            request.env['ir.http']._verify_request_recaptcha_token(CAPTCHA_ACTION)
        except UserError as error:
            return str(error)
        return None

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

    def _is_visitor_limit_reached(self, kind, maximum):
        """ Count what the visitor does, unless they have already done it too many times in the last hour. """
        address = self._get_visitor_address()
        if not address:
            return False
        key = (request.env.cr.dbname, address, kind)
        now = time.monotonic()
        with _recent_visitors_lock:
            for other_key, times in list(_recent_visitors.items()):
                if times[-1] <= now - 3600:
                    del _recent_visitors[other_key]
            times = [t for t in _recent_visitors.get(key, ()) if t > now - 3600]
            if len(times) >= maximum:
                return True
            _recent_visitors[key] = [*times, now]
        return False
