import threading
import time
from datetime import timedelta

from odoo import _, fields, http
from odoo.http import request
from odoo.tools import email_normalize

FIELD_MAX_LENGTH = {
    'name': 80,
    'email': 254,
    'phone': 30,
    'street': 120,
    'zip': 12,
    'city': 60,
    'guardian_name': 80,
    'guardian_email': 254,
    'guardian_phone': 30,
    'message': 1000,
}
ADDRESS_FIELDS = ('street', 'zip', 'city')
GUARDIAN_FIELDS = ('guardian_name', 'guardian_email', 'guardian_phone')

# The form is public: limit how many applications one visitor (IP address) can send per hour. The times
# are only kept in the memory of the server process, during one hour: the addresses are never stored.
# It leaves room for several families on the same Wi-Fi, for example on the registration day of a school.
MAX_PER_VISITOR_HOUR = 40
_recent_applications = {}
_recent_applications_lock = threading.Lock()


def sitemap_join(env, rule, qs):
    if env['website'].get_current_website().myndaris_club_join and (not qs or qs.lower() in '/club-membership'):
        yield {'loc': '/club-membership'}


class ClubMembership(http.Controller):

    # === JOIN FORM === #

    @http.route(
        '/club-membership', type='http', auth='public', methods=['GET', 'POST'], website=True,
        sitemap=sitemap_join)
    def club_join(self, **post):
        """The form to ask for a membership."""
        website = self._get_website()
        if not website.myndaris_club_join:
            raise request.not_found()
        previous = self._get_previous_application() if post.get('family') else None
        if request.httprequest.method != 'POST':
            return self._render_join(website, self._get_default_values(post, previous), previous=previous)

        values = self._clean_values(post)
        club_type, errors = self._validate(website, values, post)
        if not errors and post.get('club_website'):
            # Nobody sees this field, only the programs that fill in every form
            return request.redirect('/club-membership/received')
        if not errors and self._is_limit_reached():
            errors['common'] = _(
                "We have received too many applications from your connection. Please try again in an hour, or "
                "contact the club directly.")
        if errors:
            return self._render_join(website, {**values, 'birthdate': post.get('birthdate')}, errors, previous)
        # sudo: visitors have no access to the applications
        application = request.env['myndaris.club.application'].sudo()._submit_application(website, {
            **values,
            'type_id': club_type.id,
            'previous_id': (previous.previous_id or previous).id if previous else False,
            'lang': request.env.lang,
        }, last=self._get_previous_application())
        request.session['myndaris_club_application_id'] = application.id
        return request.redirect('/club-membership/received')

    @http.route(
        '/club-membership/received', type='http', auth='public', methods=['GET'], website=True, sitemap=False)
    def club_received(self, **kwargs):
        website = self._get_website()
        if not website.myndaris_club_join:
            raise request.not_found()
        return self._no_store(request.render('myndaris_club_members.join_received', {
            'application': self._get_previous_application(),
        }))

    # === CARDS === #

    @http.route(
        '/club-membership/card/<string:token>', type='http', auth='public', methods=['GET'], website=True,
        sitemap=False)
    def club_card(self, token, **kwargs):
        """The card on the phone. The long secret address proves that the club has sent it to the member."""
        member = self._find_member('card_token', token)
        if not member:
            return self._render_invalid_card()
        return self._render_card('myndaris_club_members.card_page', member, {'token': token})

    @http.route(
        '/club-membership/card/<string:token>/pdf', type='http', auth='public', methods=['GET'], website=True,
        sitemap=False)
    def club_card_pdf(self, token, **kwargs):
        member = self._find_member('card_token', token)
        if not member:
            return self._render_invalid_card()
        content, _type = request.env['ir.actions.report'].sudo()._render_qweb_pdf(
            'myndaris_club_members.action_report_club_card', member.ids)
        return self._no_store(request.make_response(content, headers=[
            ('Content-Type', 'application/pdf'),
            ('Content-Length', len(content)),
            ('Content-Disposition', 'attachment; filename="membership-card.pdf"'),
        ]))

    @http.route(
        '/club-membership/check/<string:token>', type='http', auth='public', methods=['GET'], website=True,
        sitemap=False)
    def club_check(self, token, **kwargs):
        """The page of the QR code: whether the card is valid today, and nothing else for strangers."""
        member = self._find_member('check_token', token)
        if not member:
            return self._render_invalid_card()
        user = request.env.user
        is_staff = (
            user.has_group('myndaris_club_members.group_club_user')
            and member.company_id in user.company_ids
        )
        timezone = member.company_id.partner_id.tz or 'UTC'
        now = fields.Datetime.now()
        return self._render_card('myndaris_club_members.check_page', member, {
            'token': token,
            'is_staff': is_staff,
            'state_name': dict(member._fields['state']._description_selection(request.env))[
                member._get_status(member.company_id._get_myndaris_club_today())[0]],
            'checked_at': request.env['ir.qweb.field.datetime'].value_to_html(now, {'tz_name': timezone, 'hide_seconds': True}),
        })

    # === HELPERS === #

    def _get_website(self):
        return request.website

    def _no_store(self, response):
        """Personal pages: out of the caches, the search engines and the addresses sent to other websites."""
        response.headers.update({
            'Cache-Control': 'no-store',
            'Referrer-Policy': 'no-referrer',
            'X-Robots-Tag': 'noindex, nofollow',
        })
        return response

    def _find_member(self, field_name, token):
        # sudo: visitors have no access to the members. Only what the page shows is read.
        Member = request.env['myndaris.club.member'].sudo()
        if not 16 <= len(token) <= 64:
            return Member
        return Member.search([(field_name, '=', token)], limit=1).filtered(
            lambda member: member._get_status(member.company_id._get_myndaris_club_today())[0] != 'left')

    def _render_card(self, template, member, values, status=200):
        club = member.company_id or self._get_website().company_id.sudo()
        return self._no_store(request.render(template, {
            'member': member,
            'club': club,
            'card': member._get_card_values() if member else None,
            **values,
        }, status=status))

    def _render_invalid_card(self):
        return self._render_card(
            'myndaris_club_members.card_invalid', request.env['myndaris.club.member'].sudo(), {}, status=404)

    def _get_types(self, website):
        # sudo: only the types that the club shows to the visitors
        return request.env['myndaris.club.type'].sudo().search([
            ('company_id', '=', website.company_id.id), ('is_public', '=', True)])

    def _get_previous_application(self):
        """The last application sent with this browser, to add the rest of the family."""
        # sudo: the number comes from the session of the visitor who sent it
        application = request.env['myndaris.club.application'].sudo().browse(
            request.session.get('myndaris_club_application_id') or []).exists()
        return application.filtered(lambda a: (
            a.state != 'rejected' and a.website_id == self._get_website()
            and a.create_date > fields.Datetime.now() - timedelta(days=1)))

    def _get_default_values(self, post, previous):
        values = {'type_id': post.get('type')}
        if previous:
            values.update({
                'type_id': str(previous.type_id.id),
                'email': previous.email,
                'phone': previous.phone,
                **{name: previous[name] for name in ADDRESS_FIELDS},
                'guardian_name': previous.guardian_name or previous.name,
                'guardian_email': previous.guardian_email or previous.email,
                'guardian_phone': previous.guardian_phone or previous.phone,
            })
        elif not request.env.user._is_public():
            # sudo: portal users read their own contact
            partner = request.env.user.partner_id.sudo()
            values.update({'name': partner.name, 'email': partner.email, 'phone': partner.phone})
        return values

    def _render_join(self, website, values, errors=None, previous=None):
        response = request.render('myndaris_club_members.join_form', {
            'club_types': self._get_types(website),
            'values': values,
            'errors': errors or {},
            'family': previous,
            'club': website.company_id.sudo(),
        })
        return self._no_store(response) if values.get('name') or previous or errors else response

    def _clean_values(self, post):
        values = {}
        for name, max_length in FIELD_MAX_LENGTH.items():
            value = post.get(name)
            value = value.replace('\x00', '') if isinstance(value, str) else ''
            if name != 'message':
                value = ' '.join(value.split())
            values[name] = value.strip()[:max_length]
        return values

    def _validate(self, website, values, post):
        """Check the form and complete the values.

        :return: the membership type chosen and the error messages by field name
        :rtype: tuple(myndaris.club.type, dict)
        """
        errors = {}
        type_id = post.get('type_id')
        values['type_id'] = type_id
        club_type = self._get_types(website).filtered(lambda t: str(t.id) == type_id)
        if not club_type:
            errors['type_id'] = _("Choose a membership type.")

        today = website.company_id.sudo()._get_myndaris_club_today()
        try:
            birthdate = fields.Date.to_date(post.get('birthdate') or None)
        except ValueError:
            birthdate = None
        if not birthdate or birthdate.year < 1900 or birthdate > today:
            errors['birthdate'] = _("Please write the date of birth.")
            birthdate = None
        age = request.env['myndaris.club.member']._get_age(birthdate, today) if birthdate else None
        if birthdate and club_type and not club_type._is_age_valid(age):
            errors['type_id'] = _("This membership type is not for the age of the new member.")
        is_minor = age is not None and age < 18

        required = ['name']
        if is_minor:
            required += GUARDIAN_FIELDS
        else:
            required.append('email')
            values.update(dict.fromkeys(GUARDIAN_FIELDS, ''))
        if website.myndaris_club_ask_address:
            required += ADDRESS_FIELDS
        else:
            values.update(dict.fromkeys(ADDRESS_FIELDS, ''))
        for name in required:
            if not values[name]:
                errors[name] = _("Please fill in this field.")
        for name in ('email', 'guardian_email'):
            if values[name]:
                email = email_normalize(values[name])
                if email:
                    values[name] = email
                else:
                    errors[name] = _("Please write a valid email address.")
        for name in ('phone', 'guardian_phone'):
            if values[name] and not 6 <= sum(char.isdigit() for char in values[name]) <= 15:
                errors[name] = _("Please write a valid phone number.")
        if not post.get('consent'):
            errors['consent'] = _("Please accept the rules to send the application.")
        values['birthdate'] = birthdate
        return club_type, errors

    def _is_limit_reached(self):
        """Count an application of the visitor, unless they already sent too many in the last hour."""
        key = (request.env.cr.dbname, request.httprequest.remote_addr)
        now = time.monotonic()
        with _recent_applications_lock:
            for other_key, times in list(_recent_applications.items()):
                if times[-1] <= now - 3600:
                    del _recent_applications[other_key]
            times = [t for t in _recent_applications.get(key, ()) if t > now - 3600]
            if len(times) >= MAX_PER_VISITOR_HOUR:
                return True
            _recent_applications[key] = [*times, now]
        return False
