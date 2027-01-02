import re
from urllib.parse import quote, urlsplit

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

DOMAIN_RE = re.compile(r'(?:[^\W_](?:[\w\-]*[^\W_])?\.)+[^\W\d_][\w\-]*(?::\d+)?(?:[/?#]\S*)?')
HANDLE_RE = re.compile(r'(?!www\.)@?([\w.\-]{1,100})', re.IGNORECASE)
URL_MAX_LENGTH = 2000

# Address of a profile from its user name.
PROFILE_URLS = {
    'linkedin': 'https://www.linkedin.com/in/%s',
    'instagram': 'https://www.instagram.com/%s',
    'facebook': 'https://www.facebook.com/%s',
    'x': 'https://x.com/%s',
    'youtube': 'https://www.youtube.com/@%s',
    'tiktok': 'https://www.tiktok.com/@%s',
    'threads': 'https://www.threads.com/@%s',
    'bluesky': 'https://bsky.app/profile/%s',
    'pinterest': 'https://www.pinterest.com/%s',
    'telegram': 'https://t.me/%s',
    'github': 'https://github.com/%s',
}
# Domains that tell the network when an address is pasted.
NETWORK_DOMAINS = {
    'linkedin.com': 'linkedin',
    'lnkd.in': 'linkedin',
    'instagram.com': 'instagram',
    'facebook.com': 'facebook',
    'fb.com': 'facebook',
    'fb.me': 'facebook',
    'x.com': 'x',
    'twitter.com': 'x',
    'youtube.com': 'youtube',
    'youtu.be': 'youtube',
    'tiktok.com': 'tiktok',
    'threads.com': 'threads',
    'threads.net': 'threads',
    'bsky.app': 'bluesky',
    'pinterest.com': 'pinterest',
    'pin.it': 'pinterest',
    't.me': 'telegram',
    'telegram.me': 'telegram',
    'github.com': 'github',
}


def clean_url(value):
    """ Return a safe web address, with https:// if it has no scheme, or False if it is not one. """
    value = (value or '').strip()
    if not value or len(value) > URL_MAX_LENGTH or re.search(r'[\x00-\x20\x7f\\"<>]', value):
        return False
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


class BusinessCardLink(models.Model):
    _name = 'myndaris.business.card.link'
    _description = "Digital Business Card Link"
    _order = 'sequence, id'

    card_id = fields.Many2one('myndaris.business.card', string="Card", required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    url = fields.Char(string="User Name or Address", required=True)
    network = fields.Selection(
        [
            ('linkedin', "LinkedIn"),
            ('instagram', "Instagram"),
            ('facebook', "Facebook"),
            ('x', "X"),
            ('youtube', "YouTube"),
            ('tiktok', "TikTok"),
            ('threads', "Threads"),
            ('bluesky', "Bluesky"),
            ('pinterest', "Pinterest"),
            ('telegram', "Telegram"),
            ('github', "GitHub"),
            ('calendar', "Book a meeting"),
            ('link', "Other link"),
        ],
        string="Type", compute='_compute_network', store=True, readonly=False, precompute=True, required=True)
    name = fields.Char(
        string="Text", translate=True, copy=True,
        help="Text of the button. Social profiles are shown with their icon and do not need it.")
    href = fields.Char(string="Final Link", compute='_compute_href', store=True)
    is_visible = fields.Boolean(string="Visible", default=True)

    @api.depends('url')
    def _compute_network(self):
        for link in self:
            host = urlsplit(clean_url(link.url) or '').hostname or ''
            network = next((
                network for domain, network in NETWORK_DOMAINS.items()
                if host == domain or host.endswith('.' + domain)), None)
            if not network and host and not HANDLE_RE.fullmatch(link.url.strip()) and link.network in PROFILE_URLS:
                # It was the profile of a network and now it is the address of another website.
                network = 'link'
            link.network = network or link.network or ('link' if host else 'linkedin')

    @api.depends('url', 'network')
    def _compute_href(self):
        for link in self:
            value = (link.url or '').strip()
            handle = HANDLE_RE.fullmatch(value)
            # "ana.garcia" can be a user name or a web address: the chosen type decides.
            if handle and link.network in PROFILE_URLS:
                link.href = PROFILE_URLS[link.network] % quote(handle[1])
            else:
                link.href = clean_url(value)

    @api.depends('name', 'network')
    @api.depends_context('lang')
    def _compute_display_name(self):
        for link in self:
            link.display_name = link._get_label()

    @api.constrains('url', 'network', 'name')
    def _check_link(self):
        for link in self:
            if not link.href:
                raise ValidationError(_(
                    "\"%s\" is not valid. Write the user name of a social profile or a web address, "
                    "for example https://www.example.com", link.url))
            if link.network == 'link' and not (link.name or '').strip():
                raise ValidationError(_("Write the text of the button for the link %s", link.url))

    @api.model_create_multi
    def create(self, vals_list):
        links = super().create(vals_list)
        links.card_id._check_own_edit({'link_ids'})
        return links

    def write(self, vals):
        self.card_id._check_own_edit({'link_ids'})
        result = super().write(vals)
        if 'card_id' in vals:
            # Nobody can move a link to a card that they cannot edit.
            self.check_access('write')
            self.card_id._check_own_edit({'link_ids'})
        return result

    def unlink(self):
        self.card_id._check_own_edit({'link_ids'})
        return super().unlink()

    def _get_label(self):
        self.ensure_one()
        return self.name or dict(self._fields['network']._description_selection(self.env)).get(self.network, '')

    def _get_render_values(self):
        """ Return what the page needs to show the link. """
        self.ensure_one()
        return {
            'icon': self.network,
            'label': self._get_label(),
            'href': self.href,
            'is_network': self.network in PROFILE_URLS,
        }
