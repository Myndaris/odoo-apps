import re
from urllib.parse import quote, urlsplit

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import email_normalize

EMAIL_RE = re.compile(r'[^\s@,;<>/]+@[^\s@,;<>/]+\.[^\s@,;<>/]+')
# A phone number, also the short ones such as 112.
PHONE_RE = re.compile(r'\+?[0-9(][0-9\s().\-]{4,24}|[0-9]{3,4}')
DOMAIN_RE = re.compile(r'(?:[^\W_](?:[\w\-]*[^\W_])?\.)+[^\W\d_][\w\-]*(?::\d+)?(?:[/?#]\S*)?')
HANDLE_RE = re.compile(r'@?([\w.\-]{1,100})')
URL_MAX_LENGTH = 2000

# Address of a profile from its user name. The other networks need the whole address: in LinkedIn, for
# example, people and companies have different ones.
PROFILE_URLS = {
    'instagram': 'https://www.instagram.com/%s',
    'facebook': 'https://www.facebook.com/%s',
    'tiktok': 'https://www.tiktok.com/@%s',
    'youtube': 'https://www.youtube.com/@%s',
    'x': 'https://x.com/%s',
    'telegram': 'https://t.me/%s',
    'pinterest': 'https://www.pinterest.com/%s',
    'threads': 'https://www.threads.com/@%s',
    'bluesky': 'https://bsky.app/profile/%s',
    'twitch': 'https://www.twitch.tv/%s',
    'github': 'https://github.com/%s',
}
# Ways of contact, without a profile or a user name.
CONTACT_NETWORKS = ('email', 'phone', 'website')
# Domains that tell the network, or the icon of a button, when an address is pasted.
NETWORK_DOMAINS = {
    'instagram.com': 'instagram',
    'facebook.com': 'facebook',
    'fb.com': 'facebook',
    'tiktok.com': 'tiktok',
    'youtube.com': 'youtube',
    'youtu.be': 'youtube',
    'x.com': 'x',
    'twitter.com': 'x',
    'linkedin.com': 'linkedin',
    'wa.me': 'whatsapp',
    'whatsapp.com': 'whatsapp',
    't.me': 'telegram',
    'pinterest.com': 'pinterest',
    'threads.com': 'threads',
    'threads.net': 'threads',
    'bsky.app': 'bluesky',
    'spotify.com': 'spotify',
    'twitch.tv': 'twitch',
    'discord.gg': 'discord',
    'discord.com': 'discord',
    'github.com': 'github',
}
ICON_BY_NETWORK = {
    'whatsapp': 'whatsapp',
    'email': 'email',
    'phone': 'phone',
    'youtube': 'video',
    'spotify': 'music',
}
# Icons that tell where the link goes, so they change with it. The others are only chosen by the user.
LINK_ICONS = {'link', 'website', *ICON_BY_NETWORK.values()}


class BioLink(models.Model):
    _name = 'myndaris.bio.link'
    _description = "Bio Links Button"
    _order = 'sequence, id'

    page_id = fields.Many2one('myndaris.bio.page', string="Page", required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    kind = fields.Selection(
        [('button', "Button"), ('heading', "Section title"), ('social', "Social profile")],
        string="Type", required=True, default='button')
    name = fields.Char(string="Text", translate=True, copy=True)
    url = fields.Char(string="Link")
    href = fields.Char(string="Final Link", compute='_compute_href', store=True)
    icon = fields.Selection(
        [
            ('none', "No icon"),
            ('link', "Link"),
            ('website', "Website"),
            ('shop', "Shopping bag"),
            ('offer', "Offer"),
            ('gift', "Gift"),
            ('calendar', "Calendar"),
            ('ticket', "Ticket"),
            ('location', "Location"),
            ('menu', "Restaurant menu"),
            ('phone', "Phone"),
            ('email', "Email"),
            ('chat', "Chat"),
            ('whatsapp', "WhatsApp"),
            ('star', "Star"),
            ('heart', "Heart"),
            ('news', "News"),
            ('book', "Book"),
            ('download', "Download"),
            ('video', "Video"),
            ('music', "Music"),
            ('podcast', "Podcast"),
            ('camera', "Camera"),
            ('job', "Briefcase"),
        ],
        compute='_compute_icon', store=True, readonly=False, precompute=True,
        help="It is suggested from the link. The preview shows how it looks.")
    network = fields.Selection(
        [
            ('instagram', "Instagram"),
            ('facebook', "Facebook"),
            ('tiktok', "TikTok"),
            ('youtube', "YouTube"),
            ('x', "X"),
            ('linkedin', "LinkedIn"),
            ('whatsapp', "WhatsApp"),
            ('telegram', "Telegram"),
            ('pinterest', "Pinterest"),
            ('threads', "Threads"),
            ('bluesky', "Bluesky"),
            ('spotify', "Spotify"),
            ('twitch', "Twitch"),
            ('discord', "Discord"),
            ('github', "GitHub"),
            ('email', "Email"),
            ('phone', "Phone"),
            ('website', "Website"),
        ],
        string="Network", compute='_compute_network', store=True, readonly=False, precompute=True)
    is_highlighted = fields.Boolean(
        string="Highlighted", help="Use the highlight color, for the button that matters most.")
    is_visible = fields.Boolean(
        string="Visible", default=True, help="Hide a button without losing it or its statistics.")
    date_start = fields.Datetime(string="Show From", help="Leave it empty to show it right away.")
    date_end = fields.Datetime(string="Show Until", help="Leave it empty to show it with no end.")
    is_live = fields.Boolean(string="Shown Now", compute='_compute_is_live')
    click_count = fields.Integer(
        string="Clicks", compute='_compute_click_count', help="Clicks in the last 30 days.")

    @api.depends('name', 'kind', 'network')
    @api.depends_context('lang')
    def _compute_display_name(self):
        networks = dict(self._fields['network']._description_selection(self.env))
        for link in self:
            link.display_name = networks.get(link.network, '') if link.kind == 'social' else link.name

    @api.depends('url', 'kind', 'network')
    def _compute_href(self):
        for link in self:
            link.href = link._get_href()

    @api.depends('url', 'kind')
    def _compute_icon(self):
        for link in self:
            suggested = ICON_BY_NETWORK.get(link._guess_network())
            if link.kind != 'button':
                link.icon = 'none'
            elif not link.icon:
                link.icon = suggested or 'link'
            elif suggested and link.icon in LINK_ICONS:
                link.icon = suggested

    @api.depends('url', 'kind')
    def _compute_network(self):
        for link in self:
            if link.kind != 'social':
                link.network = False
                continue
            network = link._guess_network()
            if not network or (network == 'phone' and link._is_number_of_profile()):
                network = link.network
            link.network = network or False

    @api.depends('is_visible', 'date_start', 'date_end')
    def _compute_is_live(self):
        now = fields.Datetime.now()
        for link in self:
            link.is_live = (
                link.is_visible
                and (not link.date_start or link.date_start <= now)
                and (not link.date_end or link.date_end > now))

    def _compute_click_count(self):
        totals = self.env['myndaris.bio.stat']._get_recent_totals([('link_id', 'in', self.ids)], ['link_id'])
        for link in self:
            link.click_count = totals.get((link._origin,), 0)

    @api.constrains('kind', 'name')
    def _check_name(self):
        for link in self:
            if link.kind != 'social' and not (link.name or '').strip():
                raise ValidationError(_("Write the text of every button and section title."))

    @api.constrains('kind', 'url', 'network')
    def _check_url(self):
        for link in self:
            if link.kind == 'heading':
                continue
            if link.kind == 'social' and not link.network:
                raise ValidationError(_("Choose the network of every social profile."))
            if not link.href and link.network == 'whatsapp':
                raise ValidationError(_(
                    "Write the WhatsApp number with its country code, for example +34 600 000 000, "
                    "or a link that starts with https://wa.me/."))
            if not link.href and link.kind == 'social' and link.network not in (*PROFILE_URLS, *CONTACT_NETWORKS):
                raise ValidationError(_(
                    "The user name is not enough for %s. Copy the whole address of the profile or channel "
                    "from your browser and paste it here.", link.display_name))
            if not link.href:
                raise ValidationError(_(
                    "The link of \"%(name)s\" is not valid: %(url)s\n"
                    "Write a web address (https://www.example.com), a page of your website (/shop), "
                    "an email address or a phone number.",
                    name=link.display_name, url=link.url or _("it is empty")))

    @api.constrains('date_start', 'date_end')
    def _check_dates(self):
        for link in self:
            if link.date_start and link.date_end and link.date_end <= link.date_start:
                raise ValidationError(_("\"%s\" has to end after it starts.", link.display_name))

    def _guess_network(self):
        """ Return the network of a pasted address, or False. """
        self.ensure_one()
        url = self._clean_url(self.url) or ''
        if url.startswith('mailto:'):
            return 'email'
        if url.startswith('tel:'):
            return 'phone'
        host = (urlsplit(url).hostname or '') if url.startswith('http') else ''
        return next((
            network for domain, network in NETWORK_DOMAINS.items()
            if host == domain or host.endswith('.' + domain)), False)

    def _is_number_of_profile(self):
        """ Return whether the number written is of the chosen network: a WhatsApp number or a user name. """
        self.ensure_one()
        value = (self.url or '').strip()
        if self.network == 'whatsapp':
            return bool(PHONE_RE.fullmatch(value))
        return self.network in PROFILE_URLS and bool(HANDLE_RE.fullmatch(value))

    def _get_href(self):
        """ Return the link for the page from what the user has written, or False if it is not valid. """
        self.ensure_one()
        value = (self.url or '').strip()
        if self.kind == 'heading' or not value:
            return False
        if self.kind == 'social':
            if self.network == 'whatsapp' and PHONE_RE.fullmatch(value):
                # wa.me wants the country code first, without + or 00.
                digits = self._get_phone_digits(value)
                if not value.startswith('+') and not digits.startswith('00'):
                    return False
                return 'https://wa.me/%s' % digits.removeprefix('00')
            handle = HANDLE_RE.fullmatch(value)
            if handle and self.network not in CONTACT_NETWORKS and self._guess_network() != self.network:
                profile_url = PROFILE_URLS.get(self.network)
                return profile_url % quote(handle[1]) if profile_url else False
        return self._clean_url(value)

    @api.model
    def _get_phone_digits(self, value):
        """ Return the digits to dial, without the optional zero of numbers like +44 (0)20 7946 0958. """
        # That zero is only for calls inside the country. Italy (39) is the exception: it is always dialled.
        if re.match(r'\+|00', value) and not re.match(r'(\+|00)\s*39', value):
            value = re.sub(r'\(\s*0\s*\)', '', value)
        return re.sub(r'\D', '', value)

    @api.model
    def _clean_url(self, value):
        """ Return a safe link: web address, page of the website, email or phone. Otherwise, False. """
        value = (value or '').strip()
        if not value or len(value) > URL_MAX_LENGTH or re.search(r'[\x00-\x1f\x7f\\]', value):
            return False
        lowered = value.lower()
        if lowered.startswith('mailto:') or EMAIL_RE.fullmatch(value):
            address, _sep, params = (value[7:] if lowered.startswith('mailto:') else value).partition('?')
            email = EMAIL_RE.fullmatch(address) and email_normalize(address)
            if not email:
                return False
            return 'mailto:' + quote(email, safe='@+') + ('?' + quote(params, safe='=&%') if params else '')
        phone = value[4:].strip() if lowered.startswith('tel:') else value
        if PHONE_RE.fullmatch(phone):
            return 'tel:' + ('+' if phone.startswith('+') else '') + self._get_phone_digits(phone)
        if re.search(r'\s', value):
            return False
        if value.startswith('/') and not value.startswith('//'):
            return value
        if DOMAIN_RE.fullmatch(value):
            value = 'https://' + value
        try:
            parts = urlsplit(value)
        except ValueError:
            return False
        if parts.scheme not in ('http', 'https') or not parts.hostname:
            return False
        # The scheme in lowercase: the keyboards of phones write Https.
        return parts.scheme + value[len(parts.scheme):]

    def _get_render_values(self):
        """ Return what the public template needs to show the link. """
        self.ensure_one()
        return {
            'id': self.id,
            'kind': self.kind,
            'name': self.display_name,
            'href': self.href,
            'icon': self.network if self.kind == 'social' else self.icon,
            'is_highlighted': self.is_highlighted,
        }
