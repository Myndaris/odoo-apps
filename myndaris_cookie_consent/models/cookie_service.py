from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from ..tools import parse_rule, split_lines


class CookieService(models.Model):
    _name = 'myndaris.cookie.service'
    _description = "Cookie Consent Service"
    _order = 'category_order, name, id'

    active = fields.Boolean(default=True)
    name = fields.Char(string="Service", required=True, translate=True)
    provider = fields.Char(help="Company that receives the data.")
    category = fields.Selection(
        [
            ('necessary', "Necessary"),
            ('preferences', "Preferences"),
            ('statistics', "Statistics"),
            ('marketing', "Marketing"),
        ],
        required=True, default='marketing',
        help="The service is blocked until the visitor accepts this category. The necessary ones are never blocked.")
    category_order = fields.Integer(compute='_compute_category_order', store=True)
    website_id = fields.Many2one(
        'website', string="Website", ondelete='cascade', index=True,
        help="Leave it empty to use the service on all your websites.")
    domains = fields.Text(
        string="Addresses",
        help="One per line. example.com includes its subdomains, example.com/maps only that part of the "
             "website, example.com/tag.js?id=AW- only the addresses with a value that starts like that, and "
             "example.* all its country domains.")
    keywords = fields.Char(
        string="Words in the Code",
        help="Scripts of your custom code that contain any of these words, separated by spaces, belong to this "
             "service. For example: fbq(")
    cookie_names = fields.Char(
        string="Cookies",
        help="Separated by commas. An asterisk at the end means any ending, for example _ga_*. The cookies saved "
             "in your domain are deleted when the visitor withdraws the consent.")
    cookie_duration = fields.Char(string="Duration", translate=True)
    description = fields.Text(string="Purpose", translate=True)
    is_listed = fields.Boolean(
        string="Show to Visitors", default=True,
        help="Show the service in the cookie settings of the website. The services found in your settings and in "
             "your custom code are always shown.")

    @api.depends('category')
    def _compute_category_order(self):
        categories = [value for value, _label in self._fields['category'].selection]
        for service in self:
            service.category_order = categories.index(service.category) if service.category else 0

    @api.constrains('domains')
    def _check_domains(self):
        for service in self:
            for line in split_lines(service.domains):
                if not parse_rule(line):
                    raise ValidationError(_("This address is not valid: %s", line))

    @api.model_create_multi
    def create(self, vals_list):
        services = super().create(vals_list)
        self._clear_website_cache()
        return services

    def write(self, vals):
        result = super().write(vals)
        self._clear_website_cache()
        return result

    def update_field_translations(self, field_name, translations, source_lang=''):
        # The translations of the texts for visitors are saved without calling write().
        result = super().update_field_translations(field_name, translations, source_lang=source_lang)
        self._clear_website_cache()
        return result

    def unlink(self):
        result = super().unlink()
        self._clear_website_cache()
        return result

    def _clear_website_cache(self):
        # The compiled pages already include which elements are blocked, and Odoo keeps the pages sent to
        # visitors for one hour, with the services they had.
        self.env.registry.clear_cache('templates')
