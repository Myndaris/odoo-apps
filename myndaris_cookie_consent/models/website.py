import functools
import hashlib
import json
import re
import time

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Domain
from odoo.http import request
from odoo.tools.misc import file_open

from ..tools import (
    NECESSARY, OPTIONAL_CATEGORIES, classify, filter_code, find_code_rules, find_elements, find_rule,
    parse_choice, parse_rule, readable_color, sort_rules, split_lines, split_url,
)

COLOR_RE = re.compile(r'#[0-9a-fA-F]{6}')
DEFAULT_COLOR = '#1F2937'
# Browsers do not keep cookies for more than 400 days.
MAX_DAYS = 395
MAX_LOG_DAYS = 3650
GOOGLE_TAG_HOST = 'googletagmanager.com'
HEAD_SCRIPT = 'myndaris_cookie_consent/static/src/js/consent_head.js'
# Cookies that Odoo saves with the campaign that brought the visitor.
ODOO_CAMPAIGN_COOKIES = 'odoo_utm_*'
# Fields of Odoo that change what the pages have to block or show.
WATCHED_FIELDS = {
    'custom_blocked_third_party_domains', 'custom_code_head', 'custom_code_footer',
    'google_analytics_key', 'plausible_shared_key', 'domain', 'cdn_activated', 'cdn_url',
}


@functools.cache
def _get_head_script_url():
    """ Return the address of consent_head.js with a key that changes with the file: browsers keep the static
    files for a week, and an old one could not work with the rest of the module.
    """
    with file_open(HEAD_SCRIPT, 'rb') as file:
        return '/%s?v=%s' % (HEAD_SCRIPT, hashlib.sha256(file.read()).hexdigest()[:12])


class Website(models.Model):
    _inherit = 'website'

    cookie_consent_enabled = fields.Boolean(string="Cookie Consent Banner", default=True)
    cookie_consent_layout = fields.Selection(
        [('bottom', "Bar at the bottom"), ('left', "Box on the left"), ('right', "Box on the right")],
        string="Cookie Banner Layout", default='bottom', required=True)
    cookie_consent_color = fields.Char(string="Cookie Banner Button Color", default=DEFAULT_COLOR)
    cookie_consent_title = fields.Char(
        string="Banner Title", translate=True,
        help="If it is empty, a standard text in the language of the visitor is used.")
    cookie_consent_message = fields.Text(
        string="Banner Message", translate=True,
        help="If it is empty, a standard text in the language of the visitor is used.")
    cookie_consent_policy_url = fields.Char(
        string="Cookie Policy Link", translate=True,
        help="For example /cookie-policy. If it is empty and the cookie policy page of Odoo exists, that one is used.")
    cookie_consent_credit = fields.Boolean(string="Credit Link in the Cookie Banner")
    cookie_consent_preferences = fields.Boolean(string="Ask for Preferences", default=True)
    cookie_consent_statistics = fields.Boolean(string="Ask for Statistics", default=True)
    cookie_consent_marketing = fields.Boolean(string="Ask for Marketing", default=True)
    cookie_consent_block_unknown = fields.Boolean(string="Block Unknown Websites", default=True)
    cookie_consent_google_advanced = fields.Boolean(string="Load the Google Tag Before the Consent")
    cookie_consent_days = fields.Integer(string="Days Until Asking Again", default=180)
    cookie_consent_log = fields.Boolean(string="Record the Consents", default=True)
    cookie_consent_log_days = fields.Integer(string="Days to Keep the Consents", default=365)
    cookie_consent_version = fields.Integer(string="Cookie Banner Version", default=1, readonly=True, copy=False)

    @api.constrains('cookie_consent_color')
    def _check_cookie_consent_color(self):
        for website in self:
            if website.cookie_consent_color and not COLOR_RE.fullmatch(website.cookie_consent_color):
                raise ValidationError(self.env._("The color must have the format #RRGGBB, for example #1F2937."))

    @api.constrains('cookie_consent_days', 'cookie_consent_log_days')
    def _check_cookie_consent_days(self):
        for website in self:
            if not 1 <= website.cookie_consent_days <= MAX_DAYS:
                raise ValidationError(self.env._("Visitors must be asked again after 1 to %s days.", MAX_DAYS))
            if not 1 <= website.cookie_consent_log_days <= MAX_LOG_DAYS:
                raise ValidationError(self.env._("The consents must be kept between 1 and %s days.", MAX_LOG_DAYS))

    @api.constrains('cookie_consent_policy_url')
    def _check_cookie_consent_policy_url(self):
        for website in self:
            url = website.cookie_consent_policy_url
            if url and not re.match(r'https?://[^\s]+$|/(?!/)\S*$', url):
                raise ValidationError(self.env._("The cookie policy must start with / or https://."))

    def write(self, vals):
        newly_asked = self.filtered(lambda website: any(
            vals.get('cookie_consent_%s' % category) and not website['cookie_consent_%s' % category]
            for category in OPTIONAL_CATEGORIES))
        result = super().write(vals)
        # Nobody has answered yet about a category that was not in the banner.
        newly_asked._cookie_consent_ask_again()
        if any(name in WATCHED_FIELDS or name.startswith('cookie_consent_') for name in vals):
            # The rules, the custom code and the services found in it are kept in this cache.
            self.env.transaction.invalidate_ormcache('templates')
        return result

    def _cookie_consent_ask_again(self):
        for website in self:
            website.cookie_consent_version += 1

    # ----------------------------------------------------------
    # Choice of the visitor
    # ----------------------------------------------------------

    def _cookie_consent_get_categories(self):
        """ Return the optional categories that are in the banner of the website. """
        self.ensure_one()
        return [name for name in OPTIONAL_CATEGORIES if self['cookie_consent_%s' % name]]

    def _cookie_consent_cookie_name(self):
        # Each website has its own choice, also when several of them share a domain.
        self.ensure_one()
        return 'myndaris_cc_%s' % self.id

    def _cookie_consent_get_choice(self):
        """ Return the set of categories accepted by the current visitor. """
        self.ensure_one()
        if not request:
            return set()
        accepted = parse_choice(
            request.cookies.get(self._cookie_consent_cookie_name()),
            self.cookie_consent_version, self.cookie_consent_days, time.time())
        return (accepted or set()) & set(self._cookie_consent_get_categories())

    def _cookie_consent_set_cookie(self, consent_ref, categories):
        self.ensure_one()
        flags = ''.join('1' if name in categories else '0' for name in OPTIONAL_CATEGORIES)
        value = '%d.%s.%d.%s' % (self.cookie_consent_version, flags, time.time(), consent_ref)
        # Not httponly: the browser reads it to release what the visitor has accepted.
        request.future_response.set_cookie(
            self._cookie_consent_cookie_name(), value, max_age=self.cookie_consent_days * 86400, expires=None,
            secure=request.httprequest.scheme == 'https', samesite='Lax')

    def _allConsentsGranted(self):
        self.ensure_one()
        if not self.cookie_consent_enabled:
            return super()._allConsentsGranted()
        return self._cookie_consent_get_choice() == set(OPTIONAL_CATEGORIES)

    def _should_remove_third_party_trackers(self):
        # The blocking of the cookies bar of Odoo depends on its own cookie: this module replaces it.
        return not self.cookie_consent_enabled and super()._should_remove_third_party_trackers()

    def _control_third_party_trackers_in_html(self, html_content):
        """ Block the elements of the custom code of the website that need consent. """
        if not html_content or not self._cookie_consent_must_block():
            return super()._control_third_party_trackers_in_html(html_content)
        # Markup: this code is written by the designers of the website and Odoo adds it as it is.
        return Markup(self._cookie_consent_filter_custom_code(str(html_content)))

    # ----------------------------------------------------------
    # Rules
    # ----------------------------------------------------------

    @api.ormcache('self.id', cache='templates')
    def _cookie_consent_get_rules(self):
        """ Return the address rules and the words to find in the code, with plain values:
        ((host, path, category, service id), ...) and ((word, category, service id), ...).
        """
        self.ensure_one()
        # sudo: visitors have no access to the services; the rules are needed to block them.
        services = self.env['myndaris.cookie.service'].sudo().search(self.website_domain())
        rules, keywords = [], []
        # If there are equal rules, the ones of this website go first.
        for service in services.sorted(lambda service: not service.website_id):
            for line in split_lines(service.domains):
                rule = parse_rule(line)
                if rule:
                    rules.append((*rule, service.category, service.id))
            if service.category != NECESSARY:
                keywords += [(word, service.category, service.id) for word in (service.keywords or '').split()]
        # Domains that the user added to the block list of the cookies bar of Odoo.
        # sudo: visitors cannot read that field.
        for line in (self.sudo().custom_blocked_third_party_domains or '').splitlines():
            # As in Odoo, the lines that start with # are comments.
            rule = None if line.startswith('#') else parse_rule(line)
            if rule:
                rules.append((*rule, 'marketing', False))
        if self.cookie_consent_google_advanced:
            rules = [
                (host, path, NECESSARY if host == GOOGLE_TAG_HOST else category, service_id)
                for host, path, category, service_id in rules
            ]
        return sort_rules(rules), tuple(keywords)

    def _cookie_consent_get_own_hosts(self):
        self.ensure_one()
        # Not the host of the request: the result is kept for all the visitors.
        urls = [self.domain, self.get_base_url()]
        if self.cdn_activated:
            urls.append(self.cdn_url)
        return {(split_url(url)[0] or '').removeprefix('www.') for url in urls if url} - {''}

    def _cookie_consent_must_block(self):
        """ The people who edit the website load everything: what they save must not be blocked. """
        self.ensure_one()
        return self.cookie_consent_enabled \
            and not self.env.user.has_group('website.group_website_restricted_editor')

    def _cookie_consent_get_block_key(self):
        """ Return a key that changes with everything that decides which elements of the templates are blocked,
        or False if nothing has to be blocked.

        Odoo keeps the compiled code of each template while its text does not change, even if the 'templates'
        cache is emptied: without this key, the changes of the services would not reach the pages.
        """
        self.ensure_one()
        if not self._cookie_consent_must_block():
            return False
        rules, keywords = self._cookie_consent_get_rules()
        values = (rules, keywords, self.cookie_consent_block_unknown, sorted(self._cookie_consent_get_own_hosts()))
        return hashlib.sha256(repr(values).encode()).hexdigest()

    def _cookie_consent_classify(self, tag, attrs, content='', is_custom_code=False):
        """ Return the category that has to be accepted before an element loads, or None. """
        self.ensure_one()
        rules, keywords = self._cookie_consent_get_rules()
        # The scripts of other modules are only blocked if they are known: they can be, for example,
        # the payment methods of the shop. The ones that the users paste are custom code in any place.
        check_unknown = self.cookie_consent_block_unknown and (tag == 'iframe' or is_custom_code)
        return classify(
            tag, attrs, rules, keywords=keywords, content=content,
            own_hosts=self._cookie_consent_get_own_hosts() if check_unknown else (),
            unknown_category='marketing' if check_unknown else None)

    @api.ormcache('self.id', 'code', cache='templates')
    def _cookie_consent_filter_custom_code(self, code):
        self.ensure_one()
        return filter_code(code, lambda element: self._cookie_consent_classify(
            element['tag'], element['attrs'], content=element['content'], is_custom_code=True))

    @api.ormcache('self.id', cache='templates')
    def _cookie_consent_get_detected_services(self):
        """ Return the ids of the services found in the settings and in the custom code of the website. """
        self.ensure_one()
        rules, keywords = self._cookie_consent_get_rules()
        urls, found = [], []
        # Odoo ignores the keys with any other beginning.
        if (self.google_analytics_key or '').startswith(('G-', 'GTM-')):
            urls.append('https://www.%s/gtag/js' % GOOGLE_TAG_HOST)
        if self.plausible_shared_key:
            urls.append(self._get_plausible_script_url())
        for code in (self.custom_code_head, self.custom_code_footer):
            for element in find_elements(str(code or '')):
                urls.append(element['attrs'].get('src'))
                found += find_code_rules(element['content'], rules, keywords)[0]
        found += [rule for rule in (find_rule(url, rules) for url in urls) if rule]
        return tuple({rule[3] for rule in found if rule[3]})

    @api.ormcache('self.id', cache='templates')
    def _cookie_consent_get_service_cookies(self):
        """ Return the names of the cookies of each optional category: ((category, (name, ...)), ...). """
        self.ensure_one()
        # sudo: visitors have no access to the services; the browser needs the names to delete the cookies.
        services = self.env['myndaris.cookie.service'].sudo().search(self.website_domain())
        cookies = {category: [] for category in OPTIONAL_CATEGORIES}
        for service in services:
            if service.category in cookies:
                cookies[service.category] += split_lines(service.cookie_names)
        cookies['marketing'].append(ODOO_CAMPAIGN_COOKIES)
        return tuple((category, tuple(names)) for category, names in cookies.items())

    def _cookie_consent_filter_content(self, code):
        """ Block the scripts that need consent in the content written by the users. The images are not checked,
        and the frames have already been.
        """
        self.ensure_one()
        return filter_code(code, lambda element: element['tag'] == 'script' and self._cookie_consent_classify(
            'script', element['attrs'], content=element['content'], is_custom_code=True))

    # ----------------------------------------------------------
    # Values for the templates
    # ----------------------------------------------------------

    def _cookie_consent_get_head_script_url(self):
        return _get_head_script_url()

    def _cookie_consent_get_head_config(self):
        """ Return the configuration of consent_head.js. """
        self.ensure_one()
        rules, _keywords = self._cookie_consent_get_rules()
        return json.dumps({
            'cookie': self._cookie_consent_cookie_name(),
            'version': self.cookie_consent_version,
            'days': self.cookie_consent_days,
            'categories': self._cookie_consent_get_categories(),
            'block': self._cookie_consent_must_block(),
            'rules': [rule[:3] for rule in rules],
            'serviceCookies': dict(self._cookie_consent_get_service_cookies()),
            'campaignCookies': {
                parameter: cookie for parameter, _field, cookie in self.env['utm.mixin'].tracking_fields()},
            'url': '/myndaris_cookie_consent/save',
        })

    def _cookie_consent_get_policy_url(self):
        self.ensure_one()
        if self.cookie_consent_policy_url:
            return self.cookie_consent_policy_url
        # sudo: only to know if the page exists and is published. This is the one of the cookies bar of Odoo.
        page = self.sudo().cookie_policy_id
        if not page:
            # The address of a page can be translated: this language always has a value.
            page = self.env['website.page'].sudo().with_context(lang='en_US').search(
                Domain('url', '=', '/cookie-policy') & Domain('is_published', '=', True) & self.website_domain(),
                limit=1)
        return page.is_published and page.with_context(lang=self.env.context.get('lang')).url

    def _cookie_consent_get_banner_values(self):
        """ Return the texts and services of the banner in the language of the visitor. """
        self.ensure_one()
        color = self.cookie_consent_color or DEFAULT_COLOR
        labels = {
            'necessary': (self.env._("Necessary"), self.env._(
                "Needed for the website to work: session, language, security and your answer to this notice. "
                "They cannot be turned off.")),
            'preferences': (self.env._("Preferences"), self.env._(
                "They remember your options or add features, such as the chat.")),
            'statistics': (self.env._("Statistics"), self.env._(
                "They help us to know how the website is used.")),
            'marketing': (self.env._("Marketing"), self.env._(
                "They measure our campaigns and show content or ads of other companies, which can follow you on "
                "other websites.")),
        }
        # sudo: visitors have no access to the services; only their public information is shown.
        services = self.env['myndaris.cookie.service'].sudo().search(self.website_domain())
        detected = self._cookie_consent_get_detected_services()
        services = services.filtered(lambda service: service.is_listed or service.id in detected)
        return {
            'layout': self.cookie_consent_layout or 'bottom',
            'style': '--o-mcc-button: %s; --o-mcc-button-text: %s;' % (color, readable_color(color)),
            'title': self.cookie_consent_title or self.env._("We use cookies"),
            'message': self.cookie_consent_message or self.env._(
                "We use our own and third-party cookies for the website to work and, only if you accept them, "
                "to remember your preferences, obtain statistics and show marketing content. You can accept them, "
                "reject them or choose, and change your mind at any time."),
            'policy_url': self._cookie_consent_get_policy_url(),
            'categories': [{
                'name': category,
                'label': labels[category][0],
                'description': labels[category][1],
                'services': services.filtered(lambda service, category=category: service.category == category),
            } for category in [NECESSARY, *self._cookie_consent_get_categories()]],
        }
