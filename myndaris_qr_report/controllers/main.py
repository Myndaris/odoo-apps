import ipaddress
import re
import secrets

from odoo import fields, http
from odoo.http import request
from odoo.tools import email_normalize, format_date, hmac

from odoo.addons.myndaris_qr_report.models.problem_report import clean_photo, open_photo
from odoo.addons.myndaris_qr_report.models.report_kind import ICON_PATHS

MAX_PHOTOS = 3
MAX_PHOTO_BYTES = 12 * 1024 * 1024
MAX_REQUEST_BYTES = MAX_PHOTOS * MAX_PHOTO_BYTES + 1024 * 1024
MAX_LENGTH = {'details': 1000, 'contact_name': 80, 'contact_phone': 30, 'contact_email': 254}
CONTACT_FIELDS = ('contact_name', 'contact_phone', 'contact_email')
OTHER = 'other'


class QrProblemReport(http.Controller):

    # === REPORT A PROBLEM === #

    @http.route(
        '/issue/<string:code>', type='http', auth='public', methods=['GET', 'POST'], website=True, multilang=False,
        sitemap=False, max_content_length=MAX_REQUEST_BYTES)
    def issue(self, code, lang=None, **post):
        """Page that opens when somebody scans a code, and reception of what they send."""
        # sudo: visitors have no access to the places. The random code proves that they have seen the label,
        # and the page only shows the public name and the texts written for them.
        point = request.env['myndaris.qr.point'].sudo()._find_by_code(code)
        if not point:
            return self._render_unknown(lang)
        point = self._use_language(point, point, lang)
        if not point._is_open():
            return self._render('myndaris_qr_report.issue_closed', point, {'point': point})
        if request.httprequest.method != 'POST':
            return self._render_form(point, {}, {})
        if post.get('confirm_subject'):
            # Only the programs that fill in every box see this one.
            return self._render('myndaris_qr_report.issue_thanks', point, {'point': point})

        values, option, errors = self._read_form(point, post)
        visitor = self._get_visitor()
        refusal = not errors and point._get_refusal(**visitor, email=values.get('contact_email'))
        if refusal:
            point._note_refusal(refusal)
            errors['limit'] = request.env._(
                "We have received many reports in a short time. Please wait a while and try again, or tell the staff directly.")
        photos = []
        if not errors:
            photos, errors = self._read_photos()
            if errors:
                request.env['myndaris.qr.wrong.file'].sudo().create(visitor)
        if errors:
            return self._render_form(point, post, errors)
        report = point._receive_report(option, {
            **values,
            'lang': request.env.lang,
            **visitor,
            'submission_key': self._clean(post.get('submission_key'), 40) or secrets.token_urlsafe(16),
        }, photos)
        return request.redirect(f'{report._get_status_path()}?sent=1&lang={request.env.lang}')

    # === FOLLOW THE REPAIR === #

    @http.route(
        '/issue/status/<string:token>', type='http', auth='public', methods=['GET'], website=True, multilang=False,
        sitemap=False)
    def issue_status(self, token, lang=None, sent=None, **kwargs):
        # sudo: the long random token of the link proves that this person sent the report.
        report = request.env['myndaris.qr.report'].sudo()._find_by_token(token)
        if not report:
            return self._render_unknown(lang)
        report = self._use_language(report, report.point_id, lang or report.lang)
        point = report.point_id
        return self._render('myndaris_qr_report.issue_status', point, {
            'point': point,
            'report': report,
            'problem': report.option_id.name or request.env._("Another problem"),
            'sent': bool(sent) and report.status == 'received',
            'received_on': self._format_day(report, report.create_date),
            'closed_on': self._format_day(report, report.closed_on),
            'has_contact': any(report[field] for field in CONTACT_FIELDS),
        })

    @http.route(
        '/issue/status/<string:token>/forget', type='http', auth='public', methods=['POST'], website=True,
        multilang=False, sitemap=False)
    def issue_forget(self, token, lang=None, **kwargs):
        """The person takes back the name and the contact details."""
        report = request.env['myndaris.qr.report'].sudo()._find_by_token(token)
        if not report:
            return self._render_unknown(lang)
        report._forget_contact()
        report = self._use_language(report, report.point_id, lang or report.lang)
        return request.redirect(f'{report._get_status_path()}?lang={request.env.lang}')

    # === WHAT THE VISITOR SENDS === #

    def _read_form(self, point, post):
        """Return the values of the report, the quick option and the errors by field."""
        errors = {}
        values = {'details': self._clean(post.get('details'), MAX_LENGTH['details'], lines=True)}
        options = {f'option-{option.id}': option for option in point.kind_id.option_ids}
        problem = post.get('problem')
        option = options.get(problem, request.env['myndaris.qr.option'])
        if not option and problem != OTHER:
            errors['problem'] = request.env._("Choose what the problem is.")
        elif not option and not values['details']:
            errors['details'] = request.env._("Tell us in a few words what the problem is.")
        if point._asks_contact():
            for field in CONTACT_FIELDS:
                values[field] = self._clean(post.get(field), MAX_LENGTH[field])
            if values['contact_email']:
                email = email_normalize(values['contact_email'])
                if not email or not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s.]{2,}', email):
                    errors['contact_email'] = request.env._("Check the email address, for example: name@example.com")
                values['contact_email'] = email
            phone = values['contact_phone']
            if phone and not (re.fullmatch(r'\+?[\d\s().\-/]+', phone) and len(re.findall(r'\d', phone)) >= 6):
                errors['contact_phone'] = request.env._("Check the phone number: it can only have numbers and spaces.")
        return values, option, errors

    def _read_photos(self):
        """Return the photos, drawn again as new files, and the errors."""
        files = [file for file in request.httprequest.files.getlist('photos') if file.filename]
        if len(files) > MAX_PHOTOS:
            return [], {'photos': request.env._("Send at most %s photos.", MAX_PHOTOS)}
        images = []
        for file in files:
            # When two reports arrive together, Odoo processes one again and only rewinds its first file.
            file.seek(0)
            data = file.read(MAX_PHOTO_BYTES + 1)
            images.append(open_photo(data) if len(data) <= MAX_PHOTO_BYTES else None)
        # Drawing a photo takes time: look at all the files before drawing the first one.
        photos = [clean_photo(image) for image in images] if all(images) else [None]
        if not all(photos):
            return [], {'photos': request.env._(
                "One of the files is not a photo or is too big. Use JPG or PNG photos of less than 12 MB.")}
        return photos, {}

    def _clean(self, text, max_length, lines=False):
        """Return the text without control characters and with a maximum length."""
        text = (text if isinstance(text, str) else '').replace('\x00', '')
        if not lines:
            text = " ".join(text.split())
        return text.strip()[:max_length] or False

    def _get_visitor(self):
        """Codes that tell apart the phones and the connections of a day, without storing the IP address."""
        if not request.session.get('myndaris_qr_visitor'):
            request.session['myndaris_qr_visitor'] = secrets.token_urlsafe(16)
        today = fields.Date.today()
        return {
            field: hmac(request.env(su=True), f'myndaris_qr_report-{field}', f'{today}|{value}')
            for field, value in (
                ('visitor_hash', request.session['myndaris_qr_visitor']),
                ('network_hash', self._get_network()),
            )}

    def _get_network(self):
        address = request.httprequest.remote_addr or ''
        try:
            address = ipaddress.ip_address(address)
            if address.version == 6:
                # A single home has many addresses that share the first half.
                address = ipaddress.ip_network((address, 64), strict=False)
        except ValueError:
            pass
        return address

    # === PAGES === #

    def _use_language(self, record, point, lang):
        """Show the page in the language chosen by the visitor, the one of the place or the one of the phone."""
        languages = self._get_languages(point)
        code = next((code for code in (lang, point.lang, request.lang.code) if code in languages), None)
        if code:
            request.update_context(lang=code)
        return record.with_context(lang=request.env.lang)

    def _get_languages(self, point):
        """Return the name of the languages of the website and of the one of the place."""
        languages = {
            language.code: language.name.split('/').pop().strip()
            for language in request.env['res.lang']._get_frontend().values()}
        if point.lang and point.lang not in languages:
            language = request.env['res.lang']._get_data(code=point.lang)
            if language:
                languages[point.lang] = language.name.split('/').pop().strip()
        return languages

    def _format_day(self, report, moment):
        if not moment:
            return ''
        zone = report.company_id.partner_id.tz or request.env.context.get('tz') or 'UTC'
        return format_date(
            request.env, fields.Datetime.context_timestamp(report.with_context(tz=zone), moment).date(),
            date_format='long')

    def _render(self, template, point, values, status=200):
        company = point.company_id or request.env['website'].sudo().get_current_website().company_id
        language = request.env['res.lang']._get_data(code=request.env.lang)
        response = request.render(template, {
            'company': company,
            'color': company._get_myndaris_qr_color(),
            'languages': self._get_languages(point),
            'page_lang': request.env.lang,
            'page_direction': language.direction or 'ltr',
            'page_path': request.httprequest.path,
            'icon_paths': ICON_PATHS,
            **values,
        }, status=status)
        # These addresses are private: keep them out of search engines, caches and other websites.
        response.headers.update({
            'Cache-Control': 'no-store',
            'Referrer-Policy': 'no-referrer',
            'X-Robots-Tag': 'noindex, nofollow',
            'X-Frame-Options': 'DENY',
        })
        return response

    def _render_unknown(self, lang):
        """The same answer for a wrong, an old and an archived code."""
        point = request.env['myndaris.qr.point'].sudo()
        self._use_language(point, point, lang)
        return self._render('myndaris_qr_report.issue_unknown', point, {}, status=404)

    def _render_form(self, point, post, errors):
        options = point.kind_id.option_ids
        reported = point._get_reported_options()
        reported_options = options.filtered(lambda option: option in reported)
        return self._render('myndaris_qr_report.issue_form', point, {
            'point': point,
            'reported_options': reported_options,
            'free_options': options - reported_options,
            'has_other_open': len(point._get_open_requests()) > len(reported_options),
            'asks_contact': point._asks_contact(),
            'post': post,
            'errors': errors,
            'max_length': MAX_LENGTH,
            'max_photos': MAX_PHOTOS,
            'submission_key': self._clean(post.get('submission_key'), 40) or secrets.token_urlsafe(16),
        })
