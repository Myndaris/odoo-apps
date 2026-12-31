import base64
import re
import unicodedata
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools.json import scriptsafe

COLOR_RE = re.compile(r'#[0-9a-fA-F]{6}')
SLUG_RE = re.compile(r'[a-z0-9]+(-[a-z0-9]+)*')
SLUG_MAX_LENGTH = 60
DESCRIPTION_MAX_LENGTH = 160
STATISTICS_DAYS = 30
QR_SIZE = 1000
MIN_CONTRAST = 4.5

COLOR_FIELDS = ('color_background', 'color_background_end', 'color_button', 'color_highlight')
# In the same order as COLOR_FIELDS.
STYLE_COLORS = {
    'clean': ('#F6F8FB', '#E1E9F4', '#FFFFFF', '#1F5EDB'),
    'night': ('#0B1020', '#231A4D', '#1C2340', '#6E4BFF'),
    'sunset': ('#C93F52', '#52288A', '#FFFFFF', '#FFD166'),
    'natural': ('#F6F1E7', '#DDE5CF', '#2F5D46', '#B04E2B'),
    'pop': ('#FFD84D', '#FFD84D', '#FFFFFF', '#FF6B9A'),
}
# Social profiles filled in on new pages: field of the website and network of the link.
WEBSITE_NETWORKS = (
    ('social_instagram', 'instagram'),
    ('social_facebook', 'facebook'),
    ('social_tiktok', 'tiktok'),
    ('social_youtube', 'youtube'),
    ('social_twitter', 'x'),
    ('social_linkedin', 'linkedin'),
)


def _get_luminance(color):
    """ Return the relative luminance of a #RRGGBB color, as WCAG 2 defines it. """
    channels = [int(color[index:index + 2], 16) / 255 for index in (1, 3, 5)]
    red, green, blue = (
        channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
        for channel in channels)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _get_contrast(color, other):
    darker, lighter = sorted((_get_luminance(color), _get_luminance(other)))
    return (lighter + 0.05) / (darker + 0.05)


def _get_ink(*backgrounds):
    """ Return the text color that is easiest to read on all these backgrounds, and its contrast. """
    contrasts = {
        ink: min(_get_contrast(ink, background) for background in backgrounds)
        for ink in ('#FFFFFF', '#14181F', '#000000')
    }
    # Pure black only where the softer one is not dark enough.
    ink = '#FFFFFF' if contrasts['#FFFFFF'] > contrasts['#14181F'] else '#14181F'
    if contrasts[ink] < MIN_CONTRAST:
        ink = max(contrasts, key=contrasts.get)
    return ink, contrasts[ink]


class BioPage(models.Model):
    _name = 'myndaris.bio.page'
    _description = "Bio Links Page"
    _order = 'name, id'

    name = fields.Char(
        required=True, translate=True, default=lambda self: self._get_default_website().name)
    website_id = fields.Many2one(
        'website', string="Website", required=True, ondelete='cascade', index=True,
        default=lambda self: self._get_default_website())
    slug = fields.Char(
        string="Address", compute='_compute_slug', store=True, readonly=False, precompute=True,
        required=True, copy=False,
        help="Last part of the address of the page. Only lowercase letters without accents, numbers and hyphens.")
    url = fields.Char(string="Full Address", compute='_compute_url')
    is_published = fields.Boolean(string="Published", copy=False)
    photo = fields.Image(string="Photo or Logo", max_width=1024, max_height=1024)
    photo_shape = fields.Selection(
        [('circle', "Circle"), ('square', "Rounded square"), ('natural', "Whole image, for logos")],
        string="Photo Shape", required=True, default='circle')
    cover = fields.Image(
        string="Cover Image", max_width=1920, max_height=1920,
        help="Optional wide image at the top of the page.")
    bio = fields.Text(
        string="Short Bio", translate=True, help="One or two sentences are enough: who you are and what you offer.")
    button_ids = fields.One2many(
        'myndaris.bio.link', 'page_id', string="Buttons", copy=True,
        domain=[('kind', 'in', ('button', 'heading'))],
        default=lambda self: self._get_default_buttons())
    social_ids = fields.One2many(
        'myndaris.bio.link', 'page_id', string="Social Profiles", copy=True,
        domain=[('kind', '=', 'social')],
        default=lambda self: self._get_default_socials())

    style = fields.Selection(
        [('clean', "Clean"), ('night', "Night"), ('sunset', "Sunset"), ('natural', "Natural"), ('pop', "Pop")],
        required=True, default='clean')
    color_background = fields.Char(
        string="Background Color", compute='_compute_colors', store=True, readonly=False, precompute=True)
    color_background_end = fields.Char(
        string="Lower Background Color", compute='_compute_colors', store=True, readonly=False, precompute=True,
        help="The background changes gently from the first color to this one. Use the same color twice for a plain background.")
    color_button = fields.Char(
        string="Button Color", compute='_compute_colors', store=True, readonly=False, precompute=True)
    color_highlight = fields.Char(
        string="Highlight Color", compute='_compute_colors', store=True, readonly=False, precompute=True)
    is_hard_to_read = fields.Boolean(compute='_compute_is_hard_to_read')
    show_credit = fields.Boolean(
        string="Show a small 'Powered by Myndaris' link",
        help="Optional credit at the bottom of the page. It is off by default.")

    meta_title = fields.Char(
        string="Title", translate=True,
        help="Title for search engines and shared links. If it is empty, the name of the page and of the website are used.")
    meta_description = fields.Char(
        string="Description", translate=True,
        help="Text below the title in search engines and shared links. If it is empty, the short bio is used.")
    share_image = fields.Image(
        string="Sharing Image", max_width=1920, max_height=1920,
        help="Image shown when somebody shares the page, ideally 1200 x 630 pixels. If it is empty, "
             "the cover or the photo is used.")

    qr_code = fields.Binary(string="QR Code", compute='_compute_qr_code')
    view_count = fields.Integer(string="Views", compute='_compute_statistics')
    click_count = fields.Integer(string="Clicks", compute='_compute_statistics')

    _sql_constraints = [
        ('slug_uniq', 'UNIQUE (website_id, slug)',
         "This website already has a page with this address. Please write a different one."),
    ]

    # === DEFAULTS === #

    @api.model
    def _get_default_website(self):
        Website = self.env['website']
        return Website.search([('company_id', 'in', self.env.companies.ids)], limit=1) or Website.search([], limit=1)

    @api.model
    def _get_default_buttons(self):
        return [
            (0, 0, {'name': _("Visit our website"), 'url': '/', 'icon': 'website', 'is_highlighted': True}),
            (0, 0, {'name': _("Contact us"), 'url': '/contactus', 'icon': 'email'}),
        ]

    @api.model
    def _get_default_socials(self):
        """ Return the social profiles already saved in the website. """
        website = self._get_default_website()
        profiles = [
            {'kind': 'social', 'network': network, 'url': website[field_name]}
            for field_name, network in WEBSITE_NETWORKS
        ]
        # Without the empty ones and those that would not let the new page be saved.
        Link = self.env['myndaris.bio.link']
        return [(0, 0, profile) for profile in profiles if Link.new(profile).href]

    # === COMPUTES === #

    @api.depends('name', 'website_id')
    def _compute_slug(self):
        given = set()
        for page in self:
            if page.slug and page._origin:
                # The address may already be in a profile or on a printed QR code.
                continue
            base = self._slugify(page.name)
            if not base:
                page.slug = False
                continue
            # sudo: the address must be free, also among pages that the user cannot see.
            taken = given | set(self.sudo().search([
                ('website_id', '=', page.website_id.id), ('slug', '=like', f'{base}%'),
            ]).mapped('slug'))
            slug, number = base, 1
            while slug in taken:
                number += 1
                slug = f'{base}-{number}'
            given.add(slug)
            page.slug = slug

    @api.depends('slug', 'website_id.domain')
    def _compute_url(self):
        for page in self:
            page.url = f'{page.website_id.get_base_url()}/links/{page.slug}' if page.slug else False

    @api.depends('style')
    def _compute_colors(self):
        for page in self:
            page.update(dict(zip(COLOR_FIELDS, STYLE_COLORS[page.style or 'clean'])))

    @api.depends(*COLOR_FIELDS)
    def _compute_is_hard_to_read(self):
        for page in self:
            colors = page._get_colors()
            contrast = _get_ink(colors['color_background'], colors['color_background_end'])[1]
            page.is_hard_to_read = contrast < MIN_CONTRAST

    @api.depends('url')
    def _compute_qr_code(self):
        for page in self:
            page.qr_code = page._get_qr_code() if page.url else False

    def _compute_statistics(self):
        totals = self.env['myndaris.bio.stat']._get_recent_totals([('page_id', 'in', self.ids)], ['page_id', 'kind'])
        for page in self:
            page.view_count = totals.get((page._origin, 'view'), 0)
            page.click_count = totals.get((page._origin, 'click'), 0)

    # === CONSTRAINTS === #

    @api.constrains('slug')
    def _check_slug(self):
        for page in self:
            if len(page.slug) > SLUG_MAX_LENGTH or not SLUG_RE.fullmatch(page.slug):
                raise ValidationError(_(
                    "The address can only have lowercase letters without accents, numbers and hyphens, "
                    "for example olive-thyme."))

    @api.constrains(*COLOR_FIELDS)
    def _check_colors(self):
        for page in self:
            if any(page[name] and not COLOR_RE.fullmatch(page[name]) for name in COLOR_FIELDS):
                raise ValidationError(_("Colors must have the format #RRGGBB, for example #1F5EDB."))

    # === CRUD === #

    def copy_data(self, default=None):
        vals_list = super().copy_data(default=default)
        if 'name' in (default or {}):
            return vals_list
        return [dict(vals, name=_("%s (copy)", page.name)) for page, vals in zip(self, vals_list)]

    # === ACTIONS === #

    def action_publish(self):
        self.is_published = True

    def action_unpublish(self):
        self.is_published = False

    def action_open(self):
        """ Open the page in a new tab: the preview while it is not published. """
        self.ensure_one()
        return {
            'type': 'ir.actions.act_url',
            'url': self.url if self.is_published else f'/links/preview/{self.id}',
            'target': 'new',
        }

    def action_download_qr(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_url',
            'url': f'/web/content/{self._name}/{self.id}/qr_code/qr-{self.slug}.png?download=true',
            'target': 'download',
        }

    def action_view_statistics(self):
        return self._get_statistics_action('myndaris_bio_links.bio_stat_action')

    def action_view_clicks(self):
        return self._get_statistics_action('myndaris_bio_links.bio_stat_action_clicks')

    def _get_statistics_action(self, xmlid):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(xmlid)
        action['domain'] = [('page_id', '=', self.id)]
        action['display_name'] = f"{action['name']}: {self.name}"
        return action

    # === HELPERS === #

    @api.model
    def _slugify(self, value):
        """ Return the value as it can be written in an address, only with ASCII characters. """
        ascii_value = unicodedata.normalize('NFKD', value or '').encode('ascii', 'ignore').decode()
        # Room for the number that makes it unique.
        slug = re.sub(r'[^a-z0-9]+', '-', ascii_value.lower())[:SLUG_MAX_LENGTH - 5].strip('-')
        return slug or ('page' if value else '')

    def _get_colors(self, overrides=None):
        """ Return the four colors of the page. The invalid or missing ones are those of its style. """
        self.ensure_one()
        overrides = overrides or {}
        style = overrides.get('style') if overrides.get('style') in STYLE_COLORS else self.style or 'clean'
        colors = {}
        for name, fallback in zip(COLOR_FIELDS, STYLE_COLORS[style]):
            color = overrides.get(name) or self[name] or ''
            colors[name] = color if COLOR_RE.fullmatch(color) else fallback
        return colors

    def _get_css_variables(self, overrides=None):
        """ Return the colors for the style attribute of the page. The texts are always readable on them. """
        colors = self._get_colors(overrides)
        background, background_end, button, highlight = (colors[name] for name in COLOR_FIELDS)
        variables = {
            'bg': background,
            'bg-end': background_end,
            'ink': _get_ink(background, background_end)[0],
            'button': button,
            'button-ink': _get_ink(button)[0],
            'highlight': highlight,
            'highlight-ink': _get_ink(highlight)[0],
        }
        return ' '.join(f'--o-mbl-{name}: {color};' for name, color in variables.items())

    def _get_qr_code(self):
        self.ensure_one()
        # A white margin around the code: phones need it to find the code on a dark leaflet.
        # For QR codes, quiet=1 is what removes the margin.
        png = self.env['ir.actions.report'].barcode(
            'QR', self.url, width=QR_SIZE, height=QR_SIZE, quiet=0, barLevel='M')
        return base64.b64encode(png)

    @api.model
    def _get_statistics_start(self):
        return fields.Date.today() - timedelta(days=STATISTICS_DAYS)

    def _get_today(self):
        """ Return the current day where the company of the website is. """
        self.ensure_one()
        timezone = self.website_id.company_id.partner_id.tz or self.create_uid.tz or 'UTC'
        return fields.Date.context_today(self.with_context(tz=timezone))

    def _get_image_url(self, kind):
        """ Return the address of an image of the page, that changes when the page is edited. """
        self.ensure_one()
        return f'/links/image/{self.id}/{kind}?v={int(self.write_date.timestamp())}'

    def _get_share_image(self):
        """ Return the address and the size of the image for shared links. The size is not always known. """
        self.ensure_one()
        website = self.website_id
        base_url = website.get_base_url()
        if self.share_image or self.cover:
            return base_url + self._get_image_url('share'), 1200, 630
        if self.photo:
            return base_url + self._get_image_url('photo'), 0, 0
        field_name = 'social_default_image' if website.has_social_default_image else 'logo'
        return base_url + website.image_url(website, field_name), 0, 0

    def _get_render_values(self, overrides=None):
        """ Return what the public template needs. Call it in sudo and in the language of the visitor. """
        self.ensure_one()
        website = self.website_id
        bio = (self.bio or '').strip()
        title = self.meta_title or (
            self.name if self.name == website.name else f'{self.name} | {website.name}')
        description = self.meta_description or ' '.join(bio.split())
        if len(description) > DESCRIPTION_MAX_LENGTH:
            description = description[:DESCRIPTION_MAX_LENGTH].rsplit(' ', 1)[0] + '…'
        image_url, image_width, image_height = self._get_share_image()
        socials = [link._get_render_values() for link in self.social_ids if link.is_live]
        style = (overrides or {}).get('style')
        return {
            'bio_page': self,
            'bio_website': website,
            'title': title,
            'description': description,
            'bio': bio,
            'initial': (self.name or '').strip()[:1].upper(),
            'buttons': [link._get_render_values() for link in self.button_ids if link.is_live],
            'socials': socials,
            'style_name': style if style in STYLE_COLORS else self.style,
            'css_variables': self._get_css_variables(overrides),
            'theme_color': self._get_colors(overrides)['color_background'],
            'image_url': image_url,
            'image_width': image_width,
            'image_height': image_height,
            'structured_data': self._get_structured_data(description, image_url, socials),
        }

    def _get_structured_data(self, description, image_url, socials):
        """ Return the description of the page for search engines, see https://schema.org/ProfilePage """
        self.ensure_one()
        owner = {
            '@type': 'Organization',
            'name': self.name,
            'url': self.website_id.get_base_url(),
            'image': image_url,
        }
        if description:
            owner['description'] = description
        profiles = [social['href'] for social in socials if social['href'].startswith('http')]
        if profiles:
            owner['sameAs'] = profiles
        return scriptsafe.dumps({
            '@context': 'https://schema.org',
            '@type': 'ProfilePage',
            'mainEntity': owner,
        })
