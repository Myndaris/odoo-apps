import re
from urllib.parse import quote, urlencode

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import email_normalize

COLOR_RE = re.compile(r'#[0-9a-fA-F]{6}')
PHONE_RE = re.compile(r'\+?[0-9\s().\-]+')
# White icons and texts on these colors keep a contrast ratio above 4.5:1 (WCAG AA).
DEFAULT_COLORS = {
    'whatsapp': '#0E7C70',
    'phone': '#1A5FB4',
    'email': '#5B4B8A',
}
ICONS = {
    'whatsapp': 'fa-whatsapp',
    'phone': 'fa-phone',
    'email': 'fa-envelope',
}


class ContactButton(models.Model):
    _name = 'myndaris.contact.button'
    _description = "Website Contact Button"
    _order = 'sequence, id'

    active = fields.Boolean(default=True)
    sequence = fields.Integer(default=10)
    website_id = fields.Many2one(
        'website', string="Website", ondelete='cascade', index=True,
        help="Leave it empty to show the button on all your websites.")
    button_type = fields.Selection(
        [('whatsapp', "WhatsApp"), ('phone', "Phone call"), ('email', "Email")],
        string="Type", required=True, default='whatsapp')
    name = fields.Char(
        string="Label", translate=True,
        help="Text of the button. If it is empty, a standard text in the language of the visitor is used.")
    phone = fields.Char(
        string="Phone Number",
        help="For WhatsApp, write the number with its country code, for example +34 600 000 000.")
    email = fields.Char(string="Email Address")
    with_message = fields.Boolean(
        string="Prepare the Message", default=True,
        help="The visitor finds the message already written and can change it before sending it.")
    message = fields.Text(
        string="Message", translate=True,
        help="{page} is replaced by the name of the page or product being viewed, and {url} by its "
             "address. If it is empty, a standard text in the language of the visitor is used.")
    follow_schedule = fields.Boolean(
        string="Hide Outside Opening Hours", default=True,
        help="Only applies if opening hours are selected in the website settings.")
    background_color = fields.Char(
        string="Button Color", compute='_compute_background_color', store=True, readonly=False)
    icon_color = fields.Char(string="Icon and Text Color", default='#FFFFFF')

    @api.depends('button_type')
    def _compute_background_color(self):
        for button in self:
            button.background_color = DEFAULT_COLORS.get(button.button_type)

    @api.depends('name', 'button_type')
    @api.depends_context('lang')
    def _compute_display_name(self):
        for button in self:
            button.display_name = button._get_label()

    @api.constrains('button_type', 'phone')
    def _check_phone(self):
        for button in self:
            if button.button_type not in ('whatsapp', 'phone'):
                continue
            phone = (button.phone or '').strip()
            digits = button._get_phone_digits()
            if not PHONE_RE.fullmatch(phone) or not 3 <= len(digits) <= 17:
                raise ValidationError(_("Write a valid phone number, for example +34 600 000 000."))
            if button.button_type == 'whatsapp' and not button._get_whatsapp_number():
                raise ValidationError(_(
                    "WhatsApp needs the full number with its country code, for example +34 600 000 000."))

    @api.constrains('button_type', 'email')
    def _check_email(self):
        for button in self:
            if button.button_type == 'email' and not email_normalize(button.email):
                raise ValidationError(_("Write a valid email address."))

    @api.constrains('background_color', 'icon_color')
    def _check_colors(self):
        for button in self:
            for color in (button.background_color, button.icon_color):
                if color and not COLOR_RE.fullmatch(color):
                    raise ValidationError(_("Colors must have the format #RRGGBB, for example #128C7E."))

    @api.model_create_multi
    def create(self, vals_list):
        buttons = super().create(vals_list)
        self._clear_page_cache()
        return buttons

    def write(self, vals):
        result = super().write(vals)
        self._clear_page_cache()
        return result

    def unlink(self):
        result = super().unlink()
        self._clear_page_cache()
        return result

    def _clear_page_cache(self):
        """ Odoo keeps the pages sent to visitors for one hour, with the buttons they had. """
        self.env.registry.clear_cache('templates')

    def _get_label(self):
        self.ensure_one()
        if self.name:
            return self.name
        return {
            'whatsapp': _("WhatsApp"),
            'phone': _("Call us"),
            'email': _("Email us"),
        }.get(self.button_type, '')

    def _get_phone_digits(self):
        """ Return the digits to dial, without the optional zero of numbers like +44 (0)20 7946 0958. """
        self.ensure_one()
        phone = (self.phone or '').strip()
        digits = re.sub(r'\D', '', phone)
        # That zero is only for calls inside the country. Italy (39) is the exception: it is always dialled.
        if (phone.startswith('+') or digits.startswith('00')) and not re.match('(00)?39', digits):
            digits = re.sub(r'\D', '', re.sub(r'\(\s*0\s*\)', '', phone))
        return digits

    def _get_whatsapp_number(self):
        """ Return the digits that wa.me expects (country code first, without + or 00), or ''. """
        self.ensure_one()
        digits = self._get_phone_digits()
        if not (self.phone or '').strip().startswith('+'):
            if not digits.startswith('00'):
                return ''
            digits = digits[2:]
        # Country codes never start with 0 and E.164 numbers have 15 digits at most.
        return digits if 7 <= len(digits) <= 15 and digits[0] != '0' else ''

    def _get_message(self, page_name, page_url):
        self.ensure_one()
        if not self.with_message:
            return ''
        message = self.message or _("Hello, I am writing about {page}: {url}")
        # Both markers are replaced in a single pass, so a page name cannot bring in another marker.
        values = {'{page}': page_name, '{url}': page_url}
        return re.sub(r'\{page\}|\{url\}', lambda match: values[match[0]], message).strip()

    def _get_href(self, page_name, page_url):
        """ Return the plain link of the button. Nothing is requested until the visitor opens it. """
        self.ensure_one()
        if self.button_type == 'phone':
            prefix = '+' if (self.phone or '').strip().startswith('+') else ''
            return 'tel:%s%s' % (prefix, self._get_phone_digits())
        message = self._get_message(page_name, page_url)
        if self.button_type == 'whatsapp':
            params = {'text': message} if message else {}
            base = 'https://wa.me/%s' % self._get_whatsapp_number()
        else:
            params = {'subject': page_name, 'body': message.replace('\n', '\r\n')} if message else {}
            base = 'mailto:%s' % quote(email_normalize(self.email) or '', safe='@')
        return base + ('?' + urlencode(params, quote_via=quote) if params else '')

    def _get_render_values(self, page_name, page_url):
        """ Return what the website template needs to show the button. """
        self.ensure_one()
        return {
            'type': self.button_type,
            'label': self._get_label(),
            'icon': ICONS[self.button_type],
            'href': self._get_href(page_name, page_url),
            'new_tab': self.button_type == 'whatsapp',
            'style': 'background-color: %s; color: %s;' % (
                self.background_color or DEFAULT_COLORS[self.button_type],
                self.icon_color or '#FFFFFF'),
        }
