import base64
import io
import re
import unicodedata
from datetime import timedelta
from urllib.parse import quote_plus

from PIL import Image, ImageOps, UnidentifiedImageError
from reportlab.graphics.barcode.qr import QrCodeWidget

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.tools import email_normalize

from ..tools import vcard
from ..tools.colors import COLOR_RE, get_contrast, get_ink, get_readable, mix
from ..tools.names import split_name
from ..tools.phones import get_dial_number
from ..tools.urls import is_public_url
from .business_card_link import clean_url

DESIGNS = [('signature', "Signature"), ('portrait', "Portrait"), ('night', "Night"), ('paper', "Paper")]
DEFAULT_DESIGN = 'signature'
DEFAULT_COLOR = '#1F4E79'
MANAGER_GROUP = 'myndaris_business_card.group_card_manager'
# What people can change in their own card. The rest is decided by whoever manages the cards.
OWN_FIELDS = {'photo', 'mobile', 'show_whatsapp', 'phone', 'email', 'about', 'link_ids'}

# What is deleted from the cards that have been switched off for a long time, besides the links.
PERSONAL_FIELDS = ('mobile', 'phone', 'email', 'job_title', 'about', 'partner_id', 'user_id', 'photo')

SLUG_RE = re.compile(r'[a-z0-9]+(-[a-z0-9]+)*')
SLUG_MAX_LENGTH = 60
# Letters that are not another one with an accent.
SLUG_LETTERS = str.maketrans({
    'ø': 'o', 'ł': 'l', 'đ': 'd', 'ð': 'd', 'þ': 'th', 'ß': 'ss', 'æ': 'ae', 'œ': 'oe', 'ı': 'i', 'ħ': 'h'})
STATISTICS_DAYS = 30
QR_SIZE = 1000
# Side of the photo inside the contact file: big enough for phones and light to download.
CONTACT_PHOTO_SIZE = 480
CARDS_PER_PAGE = 10
MAX_NAMES_IN_NOTICE = 10


class BusinessCard(models.Model):
    _name = 'myndaris.business.card'
    _description = "Digital Business Card"
    _order = 'name, id'

    name = fields.Char(string="Full Name", required=True)
    first_name = fields.Char(
        compute='_compute_split_name', store=True, readonly=False, precompute=True, copy=False,
        help="Name and surname go apart to the contacts of the phone, that are sorted by surname.")
    last_name = fields.Char(
        string="Surname", compute='_compute_split_name', store=True, readonly=False, precompute=True, copy=False)
    job_title = fields.Char(string="Job Position", translate=True)
    photo = fields.Image(max_width=1024, max_height=1024, copy=False)
    about = fields.Text(
        string="Presentation", translate=True,
        help="One or two sentences are enough: how you can help whoever receives the card.")

    company_id = fields.Many2one(
        'res.company', string="Company", required=True, index=True, default=lambda self: self.env.company)
    company_name = fields.Char(
        string="Company on the Card", compute='_compute_company_name', store=True, readonly=False, precompute=True)
    website_id = fields.Many2one(
        'website', string="Website", compute='_compute_website_id', store=True, readonly=False, precompute=True,
        required=True, ondelete='cascade', index=True)
    partner_id = fields.Many2one(
        'res.partner', string="Contact", ondelete='set null', index='btree_not_null', copy=False,
        help="Contact of Odoo that the card is about. When this person is archived or deleted in Odoo, the card is "
             "switched off.")
    user_id = fields.Many2one(
        'res.users', string="User", compute='_compute_user_id', store=True, readonly=False, precompute=True,
        ondelete='set null', index='btree_not_null', copy=False, domain=[('share', '=', False)],
        help="This user sees the card in Odoo and, if it is allowed in the settings, can edit it.")

    mobile = fields.Char()
    show_whatsapp = fields.Boolean(
        string="WhatsApp", help="Adds a WhatsApp button for the mobile number. The number needs its country code.")
    phone = fields.Char(string="Work Phone")
    email = fields.Char()
    website_url = fields.Char(
        string="Web Page", compute='_compute_website_url', store=True, readonly=False, precompute=True)
    address_id = fields.Many2one(
        'res.partner', string="Work Address", compute='_compute_address_id', store=True, readonly=False,
        precompute=True, ondelete='set null',
        help="The address of this contact is shown on the card, with a button that opens the map. Leave it empty to hide it.")
    link_ids = fields.One2many('myndaris.business.card.link', 'card_id', string="Links", copy=True)

    state = fields.Selection(
        [('draft', "Draft"), ('published', "Published"), ('off', "Switched Off")],
        string="Status", required=True, default='draft', copy=False, index=True)
    date_off = fields.Date(string="Switched Off On", compute='_compute_date_off', store=True, copy=False)
    erase_date = fields.Date(string="Details Deleted On", compute='_compute_erase_date', compute_sudo=True)
    replacement_id = fields.Many2one(
        'myndaris.business.card', string="Who Takes Over", ondelete='set null', copy=False,
        domain="[('id', '!=', id), ('website_id', '=', website_id)]",
        help="When the card is switched off, the page of the company suggests the card of this person.")
    has_left = fields.Boolean(compute='_compute_has_left', compute_sudo=True)
    slug = fields.Char(
        string="Address of the Card", compute='_compute_slug', store=True, readonly=False, precompute=True,
        required=True, copy=False,
        help="Last part of the address of the card. Only lowercase letters without accents, numbers and hyphens. "
             "Write it by hand if the name is in another alphabet.")
    url = fields.Char(string="Full Address", compute='_compute_url')
    is_url_public = fields.Boolean(compute='_compute_is_url_public')
    is_indexed = fields.Boolean(
        string="Show in Search Engines",
        help="Off: Google and other search engines are asked not to show the card. People with the address or the "
             "QR code can always open it.")

    own_design = fields.Boolean(
        string="Different Design for This Card",
        help="Off: the card has the design and the colors chosen for the whole team in the settings.")
    design = fields.Selection(DESIGNS, default=DEFAULT_DESIGN, required=True)
    color = fields.Char(string="Main Color")
    color_accent = fields.Char(string="Button Color")

    qr_code = fields.Binary(string="QR Code", compute='_compute_qr_code')
    view_count = fields.Integer(string="Visits", compute='_compute_statistics')
    save_count = fields.Integer(string="Contacts Saved", compute='_compute_statistics')
    is_manager = fields.Boolean(compute='_compute_rights')
    can_edit = fields.Boolean(compute='_compute_rights')

    _sql_constraints = [
        ('slug_uniq', 'UNIQUE (website_id, slug)',
         "There is already a card with this address. Please write a different one."),
    ]

    # === COMPUTES === #

    @api.depends('name')
    def _compute_split_name(self):
        for card in self:
            name = ' '.join((card.name or '').split())
            current = (card.first_name or '', card.last_name or '')
            if any(current) and name in (' '.join(current).strip(), ' '.join(reversed(current)).strip()):
                # It was corrected by hand and it is still right.
                continue
            card.first_name, card.last_name = split_name(name)

    @api.depends('company_id')
    def _compute_company_name(self):
        for card in self:
            card.company_name = card.company_id.name

    @api.depends('company_id')
    def _compute_website_id(self):
        Website = self.env['website']
        for card in self:
            if not card.website_id or card.website_id.company_id != card.company_id:
                card.website_id = Website.search([('company_id', '=', card.company_id.id)], limit=1) \
                    or card.website_id or Website.search([], limit=1)

    @api.depends('partner_id')
    def _compute_user_id(self):
        for card in self:
            card.user_id = card._get_contact_user() if card.partner_id else card.user_id

    @api.depends('company_id')
    def _compute_website_url(self):
        for card in self:
            website_url = card.company_id.website
            # Nobody could create cards if it is not well written in the company.
            card.website_url = website_url if clean_url(website_url) else False

    @api.depends('company_id')
    def _compute_address_id(self):
        for card in self:
            card.address_id = card.company_id.partner_id

    @api.depends('state')
    def _compute_date_off(self):
        for card in self:
            card.date_off = (card.date_off or fields.Date.today()) if card.state == 'off' else False

    @api.depends('state', 'date_off', 'website_id.myndaris_card_erase_months', 'link_ids', *PERSONAL_FIELDS)
    def _compute_erase_date(self):
        for card in self:
            months = card.website_id.myndaris_card_erase_months
            has_details = any(card[name] for name in ('link_ids', *PERSONAL_FIELDS))
            card.erase_date = fields.Date.add(card.date_off, months=months) \
                if card.state == 'off' and card.date_off and months > 0 and has_details else False

    @api.depends('partner_id.active', 'user_id.active', 'company_id')
    def _compute_has_left(self):
        for card in self:
            card.has_left = card._is_person_archived()

    @api.depends('name', 'website_id')
    def _compute_slug(self):
        given = set()
        for card in self:
            if card.slug and card._origin:
                # The address may already be on a printed QR code.
                continue
            base = self._slugify(card.name)
            if not base:
                card.slug = False
                continue
            # sudo: the address must be free, also among cards that the user cannot see.
            taken = given | set(self.sudo().search([
                ('website_id', '=', card.website_id.id), ('slug', '=like', f'{base}%'),
            ]).mapped('slug'))
            slug, number = base, 1
            while slug in taken:
                number += 1
                slug = f'{base}-{number}'
            given.add(slug)
            card.slug = slug

    @api.depends('slug', 'website_id.domain')
    def _compute_url(self):
        for card in self:
            card.url = f'{card.website_id.get_base_url()}/card/{card.slug}' if card.slug else False

    @api.depends('url')
    def _compute_is_url_public(self):
        for card in self:
            card.is_url_public = bool(card.url) and is_public_url(card.url)

    @api.depends('url')
    def _compute_qr_code(self):
        for card in self:
            card.qr_code = base64.b64encode(card._get_qr_png()) if card.url else False

    def _compute_statistics(self):
        totals = self.env['myndaris.business.card.stat']._get_recent_totals(self)
        for card in self:
            card.view_count = totals.get((card._origin, 'view'), 0)
            card.save_count = totals.get((card._origin, 'save'), 0)

    @api.depends_context('uid')
    @api.depends('user_id', 'website_id')
    def _compute_rights(self):
        is_manager = self.env.user.has_group(MANAGER_GROUP)
        for card in self:
            card.is_manager = is_manager
            card.can_edit = is_manager or (
                card.user_id == self.env.user and card.website_id.myndaris_card_self_edit)

    # === CONSTRAINTS AND ONCHANGE === #

    @api.constrains('slug')
    def _check_slug(self):
        for card in self:
            if len(card.slug) > SLUG_MAX_LENGTH or not SLUG_RE.fullmatch(card.slug):
                raise ValidationError(_(
                    "The address can only have lowercase letters without accents, numbers and hyphens, "
                    "for example ana-garcia."))

    @api.constrains('photo')
    def _check_photo(self):
        for card in self:
            photo = card.with_context(bin_size=False).photo
            if photo and not self._open_photo(photo):
                raise ValidationError(_("The photo has to be a JPG or PNG picture, so that phones can save it in the contact."))

    @api.constrains('mobile', 'phone', 'show_whatsapp')
    def _check_phones(self):
        for card in self:
            for number in (card.mobile, card.phone):
                if number and not get_dial_number(number):
                    raise ValidationError(_(
                        "\"%s\" is not a phone number. Write only one number in each field, for example +34 600 000 000.",
                        number))
            if card.show_whatsapp and not card._get_whatsapp_url():
                raise ValidationError(_(
                    "For the WhatsApp button, write the mobile number with its country code, for example +34 600 000 000."))

    @api.constrains('email')
    def _check_email(self):
        for card in self:
            # Without the name of the person: Ana <ana@example.com> would not be right in the contact of the phone.
            if card.email and (email_normalize(card.email) or '').lower() != card.email.strip().lower():
                raise ValidationError(_(
                    "\"%s\" is not an email address. Write only the address, for example ana@example.com.", card.email))

    @api.constrains('website_url')
    def _check_website_url(self):
        for card in self:
            if card.website_url and not clean_url(card.website_url):
                raise ValidationError(_(
                    "\"%s\" is not a web address. Write it like this: https://www.example.com", card.website_url))

    @api.constrains('color', 'color_accent')
    def _check_colors(self):
        for card in self:
            if any(color and not COLOR_RE.fullmatch(color) for color in (card.color, card.color_accent)):
                raise ValidationError(_("Colors must have the format #RRGGBB, for example #1F4E79."))

    @api.onchange('partner_id')
    def _onchange_partner_id(self):
        """ Fill in what is still empty with the details of the chosen contact. """
        if self.partner_id:
            values, _is_incomplete = self._get_person_values(self.partner_id, self.company_id)
            for name, value in values.items():
                if value and not self[name]:
                    self[name] = value

    # === CRUD === #

    def write(self, vals):
        self._check_own_edit(vals)
        return super().write(vals)

    def copy_data(self, default=None):
        vals_list = super().copy_data(default=default)
        if 'name' in (default or {}):
            return vals_list
        return [dict(vals, name=_("%s (copy)", card.name)) for card, vals in zip(self, vals_list)]

    def _check_own_edit(self, field_names):
        """ Let people who do not manage the cards change only some details of their own one, if it is allowed. """
        if self.env.su or self.env.user.has_group(MANAGER_GROUP):
            return
        if not all(card.website_id.myndaris_card_self_edit for card in self):
            raise AccessError(_("Your business card can only be changed by whoever manages the cards in your company."))
        if set(field_names) - OWN_FIELDS:
            raise AccessError(_(
                "You can change your photo, phones, email, presentation and links. "
                "Ask whoever manages the cards in your company to change the rest."))

    # === ACTIONS === #

    def action_publish(self):
        self.state = 'published'

    def action_switch_off(self):
        self.state = 'off'

    def action_open(self):
        """ Open the card in a new tab: the preview while it is not published. """
        self.ensure_one()
        return {
            'type': 'ir.actions.act_url',
            'url': self.url if self.state == 'published' else f'/card/preview/{self.id}',
            'target': 'new',
        }

    def action_download_qr_png(self):
        return self._get_download_action('qr.png')

    def action_download_qr_svg(self):
        return self._get_download_action('qr.svg')

    def action_download_contact(self):
        return self._get_download_action('contact.vcf')

    def _get_download_action(self, file_name):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_url',
            'url': f'/card/preview/{self.id}/{file_name}?download=1',
            'target': 'download',
        }

    def action_update_from_contact(self):
        """ Bring again the details of the contact, user or employee. What is empty there is not touched. """
        incomplete = self.browse()
        for card in self.filtered('partner_id'):
            values, is_incomplete = self._get_person_values(card.partner_id, card.company_id)
            job_title = values.pop('job_title')
            card.write({name: value for name, value in values.items() if value})
            card._replace_job_title(job_title)
            if is_incomplete:
                incomplete += card
        self._link_missing_users()
        return incomplete._get_incomplete_notice({'type': 'ir.actions.act_window_close'}) if incomplete else True

    def action_view_statistics(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('myndaris_business_card.business_card_stat_action')
        action['domain'] = [('card_id', '=', self.id)]
        action['display_name'] = f"{action['name']}: {self.name}"
        return action

    # === PEOPLE OF ODOO === #

    @api.model
    def _get_employees(self, domain):
        """ Return the public profile of the employees, or nothing if the Employees app is not installed. """
        if 'hr.employee.public' not in self.env:
            return []
        return self.env['hr.employee.public'].with_context(active_test=False).search(domain)

    @api.model
    def _get_person_values(self, partner, company):
        """ Return the details of a contact for its card, and whether some of them could not be used.

        Those of its employee profile, if any, go first.
        """
        # "mobile" is a field of the contacts only in some versions or with some apps.
        mobile = 'mobile' in partner._fields and partner['mobile']
        values = {
            'name': partner.name,
            'job_title': partner.function,
            'photo': partner.image_1920,
            'phone': partner.phone,
            'mobile': mobile,
            'email': partner.email,
        }
        employee = next(iter(self._get_employees([
            ('work_contact_id', '=', partner.id), ('company_id', '=', company.id), ('active', '=', True)])), None)
        if employee:
            values.update({name: value for name, value in {
                'name': employee.name,
                'job_title': employee.job_title,
                'photo': employee.image_1920,
                'phone': employee.work_phone,
                'mobile': employee.mobile_phone,
                'email': employee.work_email,
                'address_id': employee.address_id,
            }.items() if value})
        if self._is_drawing(values['photo']):
            values['photo'] = False
        # Without what would not let the card be saved.
        usable = {
            **values,
            'photo': self._open_photo(values['photo']) and values['photo'],
            'phone': get_dial_number(values['phone']) and values['phone'],
            'mobile': get_dial_number(values['mobile']) and values['mobile'],
            'email': email_normalize(values['email'] or ''),
        }
        return usable, any(values[name] and not usable[name] for name in values)

    def _get_incomplete_notice(self, next_action):
        """ Return the notice of the cards without some details of their contact, and then the next action. """
        names = self.mapped('name')
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'warning',
                'sticky': True,
                'title': _("Details that were not copied"),
                'message': _(
                    "These people have a phone, an email or a photo that is not valid, or two phones in the same field: %s",
                    ', '.join(names[:MAX_NAMES_IN_NOTICE]) + (', …' if len(names) > MAX_NAMES_IN_NOTICE else '')),
                'next': next_action,
            },
        }

    def _replace_job_title(self, job_title):
        """ Write a new job in all the languages: contacts have only one, and the translations are of the old job. """
        self.ensure_one()
        cards = [self.with_context(lang=code) for code, _name in self.env['res.lang'].get_installed()]
        if job_title and job_title not in [card.job_title for card in cards]:
            for card in cards:
                card.job_title = job_title

    def _get_contact_user(self):
        """ Return the user of the contact who works in the company, if there is one. """
        self.ensure_one()
        # sudo: the user may have access to other companies only.
        return self.partner_id.sudo().user_ids.filtered(lambda user: not user.share)[:1]

    def _link_missing_users(self):
        """ Find the user of the cards without one: it may have been created after the card. """
        for card in self.filtered(lambda card: card.partner_id and not card.user_id):
            user = card._get_contact_user()
            if user:
                card.user_id = user

    def _is_person_archived(self):
        """ Return whether the person of the card does not work here any more, as far as Odoo knows. """
        self.ensure_one()
        partner = self.partner_id._origin
        if any(not record.active for record in (*partner, *self.user_id)):
            return True
        employees = partner and self._get_employees([
            ('work_contact_id', '=', partner.id), ('company_id', '=', self.company_id.id)])
        return bool(employees) and not any(employee.active for employee in employees)

    @api.model
    def _switch_off_cards_of(self, field_name, records):
        """ Switch off the cards of the contacts or users that are going to be deleted. """
        # sudo: whoever deletes them may not have access to the cards.
        self.sudo().search([(field_name, 'in', records.ids), ('state', '=', 'published')]).action_switch_off()

    @api.model
    def _cron_daily(self):
        """ Switch off the cards of people who have left, and delete the details of the oldest ones. """
        self.search([('user_id', '=', False), ('partner_id', '!=', False)])._link_missing_users()
        self.search([('state', '=', 'published')]).filtered('has_left').action_switch_off()
        today = fields.Date.today()
        self.search([('state', '=', 'off')]).filtered(
            lambda card: card.erase_date and card.erase_date <= today)._erase_details()

    def _erase_details(self):
        """ Delete the personal details. The name and the address stay, so that printed QR codes still work. """
        self.link_ids.unlink()
        self.write({**dict.fromkeys(PERSONAL_FIELDS, False), 'show_whatsapp': False})

    # === DETAILS === #

    @api.model
    def _slugify(self, value):
        """ Return the value as it can be written in an address, only with ASCII characters. """
        letters = (value or '').lower().translate(SLUG_LETTERS)
        ascii_value = unicodedata.normalize('NFKD', letters).encode('ascii', 'ignore').decode()
        # Room for the number that makes it unique.
        slug = re.sub(r'[^a-z0-9]+', '-', ascii_value.lower())[:SLUG_MAX_LENGTH - 5].strip('-')
        return slug or ('card' if value else '')

    def _get_whatsapp_url(self):
        """ Return the WhatsApp link of the mobile, that needs the country code, or False. """
        self.ensure_one()
        number = (get_dial_number(self.mobile) or '').partition(',')[0]
        return f'https://wa.me/{number[1:]}' if number.startswith('+') else False

    @api.model
    def _get_address_lines(self, partner):
        """ Return the address as it is written in its country, or nothing if only the country is known. """
        if not partner.street and not partner.city:
            return []
        address = partner._display_address(without_company=True)
        return [line.strip() for line in address.splitlines() if line.strip()]

    def _get_short_url(self):
        """ Return the web address as people write it, without https:// or www. """
        self.ensure_one()
        return re.sub(r'^https?://(www\.)?|/$', '', clean_url(self.website_url) or '')

    def _get_initials(self):
        self.ensure_one()
        words = (self.first_name or self.name or '').split()[:1] + (self.last_name or '').split()[:1]
        return ''.join(word[0] for word in words).upper()

    @api.model
    def _is_drawing(self, data):
        """ Return whether it is an SVG, such as the initials that Odoo draws for the users without a photo. """
        return bool(data) and b'<svg' in base64.b64decode(data)[:1000]

    @api.model
    def _open_photo(self, data):
        """ Return the picture, or None if its format is not one that Odoo can change, such as WEBP or SVG. """
        try:
            return ImageOps.exif_transpose(Image.open(io.BytesIO(base64.b64decode(data)))) if data else None
        except (UnidentifiedImageError, OSError):
            return None

    def _get_photo_jpeg(self, size):
        """ Return the photo as a square JPEG of this size at most, or False. Phones do not read other formats. """
        self.ensure_one()
        image = self._open_photo(self.with_context(bin_size=False).photo)
        if not image:
            return False
        side = min(size, *image.size)
        # The face is usually in the upper half of the picture.
        image = ImageOps.fit(image.convert('RGBA'), (side, side), centering=(0.5, 0.2))
        result = Image.new('RGB', image.size, '#FFFFFF')
        result.paste(image, mask=image.getchannel('A'))
        stream = io.BytesIO()
        result.save(stream, 'JPEG', quality=85, optimize=True)
        return stream.getvalue()

    def _get_qr_png(self):
        self.ensure_one()
        # A white margin around the code: phones need it to find the code on a dark background.
        # For QR codes, quiet=1 is what removes the margin.
        return self.env['ir.actions.report'].barcode(
            'QR', self.url, width=QR_SIZE, height=QR_SIZE, quiet=0, barLevel='M')

    def _get_qr_svg(self):
        """ Return the QR code as a drawing, that can be printed in any size. """
        self.ensure_one()
        code = QrCodeWidget(self.url, barLevel='M').qr
        code.make()
        count, margin = code.getModuleCount(), 4
        path = []
        for row in range(count):
            column = 0
            while column < count:
                start = column
                while column < count and code.isDark(row, column):
                    column += 1
                if column > start:
                    path.append(f'M{start + margin} {row + margin}h{column - start}v1h-{column - start}z')
                column += 1
        side = count + 2 * margin
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {side} {side}" width="{QR_SIZE}" height="{QR_SIZE}" '
            f'shape-rendering="crispEdges"><path fill="#fff" d="M0 0h{side}v{side}H0z"/><path d="{"".join(path)}"/></svg>'
        ).encode()

    def _get_vcard(self):
        """ Return the contact file. Call it in the language of the visitor. """
        self.ensure_one()
        address = self.address_id
        has_address = bool(self._get_address_lines(address))
        photo = self._get_photo_jpeg(CONTACT_PHOTO_SIZE)
        properties = [
            ('N', vcard.join(self.last_name, self.first_name, '', '', '')),
            ('FN', vcard.escape(self.name)),
            ('ORG', vcard.escape(self.company_name)),
            ('TITLE', vcard.escape(self.job_title)),
            ('TEL;TYPE=CELL,VOICE', get_dial_number(self.mobile)),
            ('TEL;TYPE=WORK,VOICE', get_dial_number(self.phone)),
            ('EMAIL;TYPE=INTERNET,WORK', vcard.escape(self.email)),
            ('ADR;TYPE=WORK', has_address and vcard.join(
                '', address.street2, address.street, address.city, address.state_id.name, address.zip,
                address.country_id.name)),
            ('URL;TYPE=WORK', clean_url(self.website_url)),
            ('NOTE', vcard.escape(self.about)),
            ('PHOTO;ENCODING=b;TYPE=JPEG', photo and base64.b64encode(photo).decode()),
        ]
        # Phones show these addresses with their name.
        named_urls = [(_("Business card"), self.url)] + [
            (link._get_label(), link.href) for link in self.link_ids if link.is_visible]
        for number, (label, url) in enumerate(named_urls, start=1):
            properties += [(f'item{number}.URL', url), (f'item{number}.X-ABLabel', vcard.escape(label))]
        return vcard.build(properties)

    # === DESIGN === #

    def _get_style(self, overrides=None):
        """ Return the design and the colors of the card: its own ones or those of the whole team. """
        self.ensure_one()
        website = self.website_id
        source = overrides or {'own_design': self.own_design}
        if source.get('own_design'):
            values = {name: source.get(name) or self[name] for name in ('design', 'color', 'color_accent')}
        else:
            values = {
                'design': website.myndaris_card_design,
                'color': website.myndaris_card_own_colors and website.myndaris_card_color,
                'color_accent': website.myndaris_card_own_colors and website.myndaris_card_color_accent,
            }
        design = values['design'] if values['design'] in dict(DESIGNS) else DEFAULT_DESIGN
        color = next((
            color for color in (values['color'], self.company_id.primary_color) if COLOR_RE.fullmatch(color or '')
        ), DEFAULT_COLOR)
        accent = values['color_accent'] if COLOR_RE.fullmatch(values['color_accent'] or '') else color
        return design, color, accent

    def _get_palette(self, design, color, accent):
        """ Return all the colors of the page from the main one and the one of the button, always readable. """
        if design == 'night':
            surface = mix(color, '#0D121B', 0.84)
            palette = {
                'page': mix(color, '#05070B', 0.9),
                'surface': surface,
                'tile': mix(surface, '#FFFFFF', 0.08),
                'line': mix(surface, '#FFFFFF', 0.18),
                'ink': '#F5F7FA',
                'muted': mix(surface, '#FFFFFF', 0.72),
            }
        else:
            palette = {
                'page': mix(color, '#FFFFFF', 0.88),
                'surface': '#FFFDF8' if design == 'paper' else '#FFFFFF',
                'tile': mix(color, '#FFFFFF', 0.92),
                'line': '#E2E6EC',
                'ink': '#19212C',
                'muted': '#545F6E',
            }
        # The button has to be seen on the card, also when its color is almost the same as the background.
        button = get_readable(accent, palette['surface'], contrast=1.6)
        return {
            **palette,
            'brand': color,
            'brand-ink': get_ink(color),
            'brand-end': mix(color, '#000000', 0.32) if get_contrast(color, '#000000') > 3 else mix(color, '#FFFFFF', 0.18),
            'link': get_readable(color, palette['surface'], palette['tile']),
            'button': button,
            'button-ink': get_ink(button),
        }

    # === WHAT VISITORS SEE === #

    def _get_image_version(self):
        """ Return a number that changes with each edition, so that browsers can keep the images. """
        self.ensure_one()
        return int(max(self.write_date, self.company_id.write_date).timestamp())

    def _get_logo_company(self):
        """ Return the company if it has its own logo, not the grey one that Odoo gives to new companies. """
        self.ensure_one()
        return self.company_id.filtered(lambda company: not company.uses_default_logo)

    def _get_contact_actions(self, mobile, phone, email, address_lines, website_url=None, whatsapp_url=None):
        """ Return the buttons to contact somebody, with the text of each one. """
        number = mobile or phone
        actions = [
            number and {'icon': 'phone', 'label': _("Call"), 'href': f'tel:{get_dial_number(number)}'},
            whatsapp_url and {'icon': 'whatsapp', 'label': _("WhatsApp"), 'href': whatsapp_url, 'new_tab': True},
            email and {'icon': 'email', 'label': _("Email"), 'href': f'mailto:{email_normalize(email)}'},
            address_lines and {
                'icon': 'location', 'label': _("Map"), 'new_tab': True,
                'href': 'https://www.google.com/maps/search/?api=1&query=' + quote_plus(', '.join(address_lines)),
            },
            website_url and {'icon': 'website', 'label': _("Website"), 'href': website_url, 'new_tab': True},
        ]
        return [action for action in actions if action]

    def _get_details(self, address_lines, website_url, map_url):
        """ Return the written details of the card: what it is, its text and its link. """
        self.ensure_one()
        details = [
            self.mobile and {
                'icon': 'mobile', 'label': _("Mobile"), 'lines': [self.mobile],
                'href': f'tel:{get_dial_number(self.mobile)}'},
            self.phone and {
                'icon': 'phone', 'label': _("Work phone"), 'lines': [self.phone],
                'href': f'tel:{get_dial_number(self.phone)}'},
            self.email and {
                'icon': 'email', 'label': _("Email"), 'lines': [self.email],
                'href': f'mailto:{email_normalize(self.email)}'},
            website_url and {
                'icon': 'website', 'label': _("Website"), 'href': website_url, 'new_tab': True,
                'lines': [self._get_short_url()]},
            address_lines and {
                'icon': 'location', 'label': _("Address"), 'lines': address_lines, 'href': map_url, 'new_tab': True},
        ]
        return [detail for detail in details if detail]

    def _get_render_values(self, overrides=None):
        """ Return what the page of the card needs. Call it in sudo and in the language of the visitor. """
        self.ensure_one()
        design, color, accent = self._get_style(overrides)
        palette = self._get_palette(design, color, accent)
        address_lines = self._get_address_lines(self.address_id)
        website_url = clean_url(self.website_url)
        actions = self._get_contact_actions(
            self.mobile, self.phone, self.email, address_lines,
            whatsapp_url=self.show_whatsapp and self._get_whatsapp_url())
        map_url = next((action['href'] for action in actions if action['icon'] == 'location'), None)
        links = [link._get_render_values() for link in self.link_ids if link.is_visible]
        description = [self.job_title, self.company_name]
        return {
            'card': self,
            'design': design,
            'palette': palette,
            'title': self.name,
            'description': ' · '.join(text for text in description if text),
            'initials': self._get_initials(),
            'actions': actions,
            'details': self._get_details(address_lines, website_url, map_url),
            'socials': [link for link in links if link['is_network']],
            'links': [link for link in links if not link['is_network']],
            'logo_company': self._get_logo_company(),
            'image_version': self._get_image_version(),
        }

    def _get_off_render_values(self, overrides=None):
        """ Return what the page of the company needs, shown instead of a card that is switched off. """
        self.ensure_one()
        design, color, accent = self._get_style(overrides)
        # This page has no photo: the other designs need it.
        design = design if design in ('night', 'paper') else 'signature'
        company = self.company_id
        address_lines = self._get_address_lines(company.partner_id)
        actions = self._get_contact_actions(
            None, get_dial_number(company.phone) and company.phone,
            email_normalize(company.email or '') and company.email, address_lines,
            website_url=clean_url(company.website) or self.website_id.get_base_url())
        if any(action['icon'] in ('phone', 'email') for action in actions):
            message = _("This business card is no longer in use. We will be happy to help you: write to us or call us.")
        else:
            message = _("This business card is no longer in use. Visit our website to contact us.")
        replacement = self.replacement_id
        if replacement.state != 'published' or replacement.has_left:
            replacement = replacement.browse()
        return {
            'card': self,
            'design': design,
            'palette': self._get_palette(design, color, accent),
            'title': company.name,
            'description': '',
            'message': self.website_id.myndaris_card_off_message or message,
            'actions': actions,
            'replacement': replacement,
            'logo_company': self._get_logo_company(),
            'image_version': self._get_image_version(),
        }

    # === PRINTED SHEETS === #

    def _get_sheets(self, copies=1):
        """ Return the cards of each printed page. With copies, each person has a page of their own. """
        if copies > 1:
            return [[card] * copies for card in self]
        return [self[start:start + CARDS_PER_PAGE] for start in range(0, len(self), CARDS_PER_PAGE)]

    def _get_print_values(self):
        """ Return, for each card, the colors and the photo to print it on white paper. """
        values = {}
        for card in self:
            color = card._get_style()[1]
            photo = card._get_photo_jpeg(CONTACT_PHOTO_SIZE)
            values[card.id] = {
                'color': color,
                'ink': get_ink(color),
                'text_color': get_readable(color, '#FFFFFF'),
                'photo': photo and 'data:image/jpeg;base64,' + base64.b64encode(photo).decode(),
                'website': card._get_short_url(),
                'address': ', '.join(card._get_address_lines(card.address_id)),
            }
        return values

    # === STATISTICS === #

    @api.model
    def _get_statistics_start(self):
        return fields.Date.today() - timedelta(days=STATISTICS_DAYS)

    def _get_today(self):
        """ Return the current day where the company is. """
        self.ensure_one()
        timezone = self.company_id.partner_id.tz or self.create_uid.tz or 'UTC'
        return fields.Date.context_today(self.with_context(tz=timezone))
