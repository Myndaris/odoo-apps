import re
from collections import defaultdict
from urllib.parse import quote

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import email_normalize
from odoo.tools.translate import html_translate

from .website import get_host

NUMBER = r'([+-]?\d{1,3}(?:[.,]\d+)?)'
POSITION_RE = re.compile(rf'\(?\s*{NUMBER}\s*(?:[,;]\s*|\s+){NUMBER}\s*\)?')

PHONE_SEPARATOR = r'(?:/|\s[-–]\s)'
# The start of a phone when it is written apart from the rest: "02/290 34 90", "+49 30/1234567".
PHONE_AREA_RE = re.compile(rf'^(?=[+0])((?:[+\s().-]*\d){{1,7}}[\s().]*?){PHONE_SEPARATOR}')
# What can follow a phone: another one, an extension or any other text.
PHONE_END_RE = re.compile(rf'{PHONE_SEPARATOR}|[;,|#]|[^\W\d_]|(?!^)\+')

ADDRESS_FIELDS = ('street', 'street2', 'zip', 'city', 'state_id', 'country_id')

# Types of https://schema.org/LocalBusiness
BUSINESS_TYPES = [
    ('Store', "Shop (any kind)"),
    ('AutoDealer', "Car dealer"),
    ('AutoRepair', "Car repair"),
    ('Bakery', "Bakery"),
    ('BeautySalon', "Beauty salon"),
    ('BookStore', "Bookshop"),
    ('CafeOrCoffeeShop', "Café"),
    ('ClothingStore', "Clothing shop"),
    ('ElectronicsStore', "Electronics shop"),
    ('FurnitureStore', "Furniture shop"),
    ('GardenStore', "Garden centre"),
    ('GroceryStore', "Food shop"),
    ('HairSalon', "Hairdresser"),
    ('HardwareStore', "Hardware shop"),
    ('JewelryStore', "Jeweller"),
    ('Pharmacy', "Pharmacy"),
    ('PetStore', "Pet shop"),
    ('Restaurant', "Restaurant"),
    ('ShoeStore', "Shoe shop"),
    ('SportingGoodsStore', "Sports shop"),
    ('ToyStore', "Toy shop"),
    ('LocalBusiness', "Other local business"),
]


class Store(models.Model):
    _name = 'myndaris.store'
    _description = "Store"
    _inherit = ['image.mixin', 'website.seo.metadata', 'website.published.multi.mixin']
    _order = 'sequence, name, id'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    partner_id = fields.Many2one(
        'res.partner', string="Contact", index='btree_not_null', ondelete='set null', copy=False,
        groups='base.group_user',
        help="Contact this store was created from. Visitors do not see it.")

    street = fields.Char()
    street2 = fields.Char()
    zip = fields.Char(string="Postcode")
    city = fields.Char()
    state_id = fields.Many2one(
        'res.country.state', string="State", ondelete='restrict',
        domain="[('country_id', '=?', country_id)]")
    country_id = fields.Many2one(
        'res.country', string="Country", ondelete='restrict',
        default=lambda self: self.env.company.country_id)

    latitude = fields.Float(digits=(10, 7), copy=False)
    longitude = fields.Float(digits=(10, 7), copy=False)
    position = fields.Char(
        compute='_compute_position', inverse='_inverse_position', copy=False,
        help="Latitude and longitude, for example 40.416775, -3.703790. You can paste them from any map.")

    phone = fields.Char()
    email = fields.Char()
    website_link = fields.Char(string="Web Page", help="Own web page of this store, if it has one.")
    service_ids = fields.Many2many(
        'myndaris.store.service', string="Services",
        help="Visitors can filter the stores by service, for example Parking or Repairs.")
    opening_ids = fields.One2many('myndaris.store.opening', 'store_id', string="Opening Hours", copy=True)
    opening_notes = fields.Text(
        string="More About the Opening Hours", translate=True,
        help="Shown under the hours, for example: Closed on public holidays.")
    business_type = fields.Selection(
        BUSINESS_TYPES, string="Type of Business", required=True, default='Store',
        help="Search engines use it to understand what this store is. Visitors do not see it.")
    description = fields.Html(
        translate=html_translate, sanitize_overridable=True, sanitize_attributes=False, sanitize_form=False)

    def _default_is_published(self):
        return True

    # ------------------------------------------------------------
    # Fields
    # ------------------------------------------------------------

    @api.depends_context('lang')
    @api.depends('name')
    def _compute_website_url(self):
        super()._compute_website_url()
        for store in self:
            if store.id:
                store.website_url = '/stores/%s' % self.env['ir.http']._slug(store)

    @api.depends('latitude', 'longitude')
    def _compute_position(self):
        for store in self:
            store.position = store._has_position() and '%.6f, %.6f' % (store.latitude, store.longitude)

    def _inverse_position(self):
        for store in self:
            store.latitude, store.longitude = self._parse_position(store.position)

    @api.model
    def _parse_position(self, position):
        """ Return the latitude and longitude written as text, also with decimal commas. """
        if not (position or '').strip():
            return 0, 0
        match = POSITION_RE.fullmatch(position.strip())
        if not match:
            raise ValidationError(_(
                "Write the position as latitude and longitude, for example 40.416775, -3.703790."))
        return tuple(float(number.replace(',', '.')) for number in match.groups())

    @api.onchange('country_id')
    def _onchange_country_id(self):
        if self.state_id.country_id != self.country_id:
            self.state_id = False

    @api.onchange('state_id')
    def _onchange_state_id(self):
        if self.state_id:
            self.country_id = self.state_id.country_id

    @api.constrains('latitude', 'longitude')
    def _check_position(self):
        for store in self:
            if not self._is_position(store.latitude, store.longitude):
                raise ValidationError(_(
                    "The latitude goes from -90 to 90 and the longitude from -180 to 180. "
                    "Check that they are not swapped."))

    @api.model
    def _is_position(self, latitude, longitude):
        return -90 <= latitude <= 90 and -180 <= longitude <= 180

    @api.constrains('email')
    def _check_email(self):
        for store in self:
            if store.email and not email_normalize(store.email):
                raise ValidationError(_("Write a valid email address."))

    @api.constrains('website_link')
    def _check_website_link(self):
        for store in self:
            if store.website_link and not self._is_web_page(store.website_link):
                raise ValidationError(_("The web page must be an address such as https://www.example.com."))

    @api.model
    def _is_web_page(self, link):
        return bool(re.match(r'https?://', link, re.IGNORECASE) and get_host(link))

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([self._clean_link(vals) for vals in vals_list])

    def write(self, vals):
        return super().write(self._clean_link(vals))

    @api.model
    def _clean_link(self, vals):
        """ Accept web pages written without https://. """
        link = (vals.get('website_link') or '').strip()
        if link and '://' not in link:
            link = 'https://' + link
        return dict(vals, website_link=link) if link else vals

    def copy_data(self, default=None):
        """ A copy is not published until somebody has changed its data. """
        return super().copy_data({'is_published': False, **(default or {})})

    # ------------------------------------------------------------
    # Contacts
    # ------------------------------------------------------------

    @api.model
    def _get_partner_position(self, partner):
        """ Return the latitude and longitude of a contact, or False if it has none or they are not possible. """
        position = partner.partner_latitude, partner.partner_longitude
        return any(position) and self._is_position(*position) and position

    @api.model
    def _prepare_vals_from_partner(self, partner):
        """ Return the data of a contact. A wrong email, web page or position is left out, so that one contact
        does not stop the import of all the others. """
        link = self._clean_link({'website_link': partner.website})['website_link']
        vals = {
            'name': partner.name or partner.commercial_partner_id.name or partner.display_name,
            'street': partner.street,
            'street2': partner.street2,
            'zip': partner.zip,
            'city': partner.city,
            'state_id': partner.state_id.id,
            'country_id': partner.country_id.id,
            'phone': partner.phone or partner.mobile,
            'email': email_normalize(partner.email),
            'website_link': link and self._is_web_page(link) and link,
        }
        position = self._get_partner_position(partner)
        if position:
            vals['latitude'], vals['longitude'] = position
        return vals

    def action_update_from_partner(self):
        """ Copy again the data of the contact. The address is copied whole, also its empty lines, so that it is
        never a mixture of two. Of the rest, what the contact does not have is kept. """
        moved = self.browse()
        for store in self.filtered('partner_id'):
            partner = store.partner_id
            vals = self._prepare_vals_from_partner(partner)
            address = {name: vals.pop(name) or False for name in ADDRESS_FIELDS}
            position = {name: vals.pop(name) for name in ('latitude', 'longitude') if name in vals}
            vals = {**{name: value for name, value in vals.items() if value}, **position}
            if any(address.values()):
                changed = any((store[name] or False) != (partner[name] or False) for name in ADDRESS_FIELDS)
                if changed and not position and store._has_position():
                    # The old position would take the visitors to the old place.
                    vals.update(latitude=0, longitude=0)
                    moved |= store
                vals.update(address)
            store.write(vals)
        if not moved:
            return False
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'warning',
                'sticky': True,
                'message': _(
                    "The address has changed and the contact has no position on the map. "
                    "Choose the position of the store again."),
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }

    # ------------------------------------------------------------
    # Website
    # ------------------------------------------------------------

    @api.model
    def get_map_settings(self, website_id=False):
        """ Return the map service to choose the position of a store in its form. """
        self.check_access('read')
        website = self.env['website'].browse(website_id) or self.env['website'].search([], limit=1)
        return website._get_myndaris_stores_map()

    def _has_position(self):
        self.ensure_one()
        return bool(self.latitude or self.longitude)

    def _get_address_lines(self, with_country=True):
        """ Return the address in the order used in its country, one text per line. """
        self.ensure_one()
        address_format = self.country_id.address_format \
            or self.env['res.partner']._get_default_address_format()
        address = address_format % defaultdict(str, {
            'street': self.street or '',
            'street2': self.street2 or '',
            'zip': self.zip or '',
            'city': self.city or '',
            'state_code': self.state_id.code or '',
            'state_name': self.state_id.name or '',
            'country_code': with_country and self.country_id.code or '',
            'country_name': with_country and self.country_id.name or '',
        })
        lines = [' '.join(line.split()).strip(' ,') for line in address.splitlines()]
        return [line for line in lines if line]

    def _get_phone_href(self):
        """ Return the link that calls the first number of the phone, or nothing if that number is not clear. """
        self.ensure_one()
        # "Tel. (+34) 600 000 000" starts at the plus sign.
        phone = re.sub(r'^[^+\d]+', '', self.phone or '')
        if re.match(r'\+|00', phone) and not re.match(r'(\+|00)\s*39', phone):
            # +44 (0)20 7946 0958: that zero is only for calls inside the country, except in Italy.
            phone = re.sub(r'\(\s*0\s*\)', '', phone)
        phone = PHONE_AREA_RE.sub(r'\1 ', phone)
        number = PHONE_END_RE.split(phone, maxsplit=1)[0]
        digits = re.sub(r'\D', '', number)
        # Before another text, a short number is probably only a part of it, as in "1-800-FLOWERS".
        if not (5 if number == phone else 8) <= len(digits) <= 15:
            return ''
        return 'tel:%s%s' % ('+' if number.startswith('+') else '', digits)

    def _get_directions_url(self, service):
        """ Return the plain link to the directions. Nothing is requested until the visitor opens it. """
        self.ensure_one()
        if self._has_position():
            destination = '%.6f,%.6f' % (self.latitude, self.longitude)
        elif self.street or self.city:
            destination = ', '.join(self._get_address_lines())
        else:
            return False
        if service == 'google':
            return 'https://www.google.com/maps/dir/?api=1&destination=%s' % quote(destination, safe='')
        return 'https://www.openstreetmap.org/directions?to=%s' % quote(destination, safe='')

    def _get_opening_groups(self):
        """ Return the opening hours as [days, [hours, hours…]], with the shifts of the same days together. """
        self.ensure_one()
        groups = {}
        # sudo: visitors can only read the published stores, not their lines.
        for opening in self.sudo().opening_ids:
            key = (opening.day_from, opening.day_to)
            groups.setdefault(key, (opening._get_days_label(), []))[1].append(opening._get_hours_label())
        return list(groups.values())

    def _get_website_values(self, website, with_country=True):
        """ Return what the pages of the website show of the store. """
        self.ensure_one()
        # sudo: visitors have no access to the services.
        services = self.sudo().service_ids
        address = self._get_address_lines(with_country)
        return {
            'store': self,
            'address': address,
            'phone_href': self._get_phone_href(),
            'openings': self._get_opening_groups(),
            'services': services,
            'service_ids': ' '.join(str(service_id) for service_id in services.ids),
            'directions': self._get_directions_url(website.myndaris_stores_directions),
            'has_position': self._has_position(),
            'position': '%.6f,%.6f' % (self.latitude, self.longitude) if self._has_position() else None,
            'search': ' '.join([self.name, *self._get_address_lines(), self.state_id.name or '']),
        }

    def _get_structured_data(self, url, base_url):
        """ Return the store as a LocalBusiness of schema.org, for the local results of search engines. """
        self.ensure_one()
        data = {
            '@type': self.business_type,
            '@id': f'{url}#store',
            'name': self.name,
            'url': url,
        }
        street = ', '.join(part for part in (self.street, self.street2) if part)
        address = {
            'streetAddress': street,
            'postalCode': self.zip,
            'addressLocality': self.city,
            'addressRegion': self.state_id.name,
            'addressCountry': self.country_id.code,
        }
        if any(address.values()):
            data['address'] = {'@type': 'PostalAddress', **{key: value for key, value in address.items() if value}}
        if self._has_position():
            data['geo'] = {
                '@type': 'GeoCoordinates',
                'latitude': round(self.latitude, 6),
                'longitude': round(self.longitude, 6),
            }
        if self.phone:
            data['telephone'] = self.phone
        if self.email:
            data['email'] = self.email
        if self.website_link:
            data['sameAs'] = self.website_link
        if self.image_128:
            data['image'] = base_url + self.env['website'].image_url(self, 'image_1024')
        # sudo: visitors have no access to the lines with the opening hours.
        openings = self.sudo().opening_ids
        if openings:
            data['openingHoursSpecification'] = [opening._get_structured_data() for opening in openings]
        return data

    def _default_website_meta(self):
        res = super()._default_website_meta()
        description = ', '.join(self._get_address_lines())
        if self.phone:
            description = ' · '.join(filter(None, [description, self.phone]))
        for days, hours in self._get_opening_groups():
            description = ' · '.join(filter(None, [description, '%s: %s' % (days, ', '.join(hours))]))
        res['default_opengraph']['og:title'] = res['default_twitter']['twitter:title'] = self.name
        if description:
            res['default_opengraph']['og:description'] = description
            res['default_twitter']['twitter:description'] = description
            res['default_meta_description'] = description
        if self.image_128:
            image = self.env['website'].image_url(self, 'image_1024')
            res['default_opengraph']['og:image'] = res['default_twitter']['twitter:image'] = image
        return res
