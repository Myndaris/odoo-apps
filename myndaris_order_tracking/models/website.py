from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import email_normalize

TRACKING_URL = '/track-order'


class Website(models.Model):
    _inherit = 'website'

    myndaris_tracking_enabled = fields.Boolean(string="Order Tracking Page", default=True)
    myndaris_tracking_identify = fields.Selection(
        [
            ('email', "Order number and email"),
            ('postcode', "Order number and postcode"),
            ('both', "Order number and email or postcode"),
        ], string="Data to Find an Order", default='email', required=True)
    myndaris_tracking_all_orders = fields.Boolean(
        string="Track Orders Created by the Team", default=True,
        help="Confirmed orders that did not come from the online shop, such as those taken by phone.")
    myndaris_tracking_show_products = fields.Boolean(string="Show Products in the Order Tracking", default=True)
    myndaris_tracking_delivery_means = fields.Selection(
        [
            ('shipped', "The products have left and the customer will receive them later"),
            ('delivered', "The customer already has the products"),
        ], string="Meaning of a Delivery Done in Odoo", default='shipped', required=True)
    myndaris_tracking_arrival_days = fields.Integer(string="Days an Order Is on Its Way", default=7)
    myndaris_tracking_max_days = fields.Integer(string="Days to Show an Order after Its Last Change", default=90)
    myndaris_tracking_intro = fields.Text(string="Order Tracking Introduction", translate=True)
    myndaris_tracking_contact_text = fields.Text(string="Order Questions Text", translate=True)
    myndaris_tracking_contact_email = fields.Char(string="Order Questions Email")
    myndaris_tracking_contact_phone = fields.Char(string="Order Questions Phone")
    myndaris_tracking_footer = fields.Boolean(string="Order Tracking Link in the Footer", default=True)
    myndaris_tracking_menu = fields.Boolean(string="Order Tracking Link in the Menu")
    myndaris_tracking_mail_button = fields.Boolean(string="Order Tracking Button in the Emails", default=True)
    myndaris_tracking_note_mail = fields.Boolean(string="Email the Customer When the Public Note Changes")
    myndaris_tracking_credit = fields.Boolean(
        string="Show a small 'Powered by Myndaris' link under the order tracking page")

    @api.constrains('myndaris_tracking_arrival_days', 'myndaris_tracking_max_days')
    def _check_myndaris_tracking_days(self):
        for website in self:
            if not 1 <= website.myndaris_tracking_max_days <= 3650:
                raise ValidationError(self.env._("The days to show an order must be between 1 and 3650."))
            if website.myndaris_tracking_arrival_days < 0:
                raise ValidationError(self.env._("The days on its way cannot be negative."))

    @api.constrains('myndaris_tracking_contact_email')
    def _check_myndaris_tracking_contact_email(self):
        for website in self:
            email = website.myndaris_tracking_contact_email
            if email and not email_normalize(email):
                raise ValidationError(self.env._("The email for the questions about orders is not valid."))

    @api.model_create_multi
    def create(self, vals_list):
        websites = super().create(vals_list)
        websites.filtered('myndaris_tracking_menu')._update_myndaris_tracking_menu()
        return websites

    def write(self, vals):
        result = super().write(vals)
        if 'myndaris_tracking_menu' in vals:
            self._update_myndaris_tracking_menu()
        if any(name.startswith('myndaris_tracking_') for name in vals):
            # The menu and the footer that visitors receive from the cache contain the link.
            self.env.transaction.invalidate_ormcache('templates')
        return result

    def _update_myndaris_tracking_menu(self):
        """ Add the page to the main menu of the website, or remove it. """
        Menu = self.env['website.menu']
        languages = [code for code, _name in self.env['res.lang'].get_installed()]
        for website in self:
            menus = Menu.search([('website_id', '=', website.id), ('url', '=', TRACKING_URL)])
            if not website.myndaris_tracking_menu:
                menus.unlink()
            elif not menus and website.menu_id:
                menu = Menu.create({
                    'name': "Track your order",
                    'url': TRACKING_URL,
                    'parent_id': website.menu_id.id,
                    'website_id': website.id,
                    'sequence': 60,
                })
                for code in languages:
                    menu.with_context(lang=code).name = self.with_context(lang=code).env._("Track your order")

    def _get_myndaris_tracking_contact(self, order_name=None):
        """ Return how to ask the shop about an order. Without data of its own, that of the company. """
        self.ensure_one()
        # sudo: visitors cannot read the company.
        website = self.sudo()
        return {
            'text': website.myndaris_tracking_contact_text or '',
            'email': website.myndaris_tracking_contact_email or website.company_id.email or '',
            'phone': website.myndaris_tracking_contact_phone or website.company_id.phone or '',
            'subject': self.env._("Question about the order %s", order_name) if order_name else '',
        }

    def get_suggested_controllers(self):
        controllers = super().get_suggested_controllers()
        controllers.append((
            self.env._("Track your order"), self.env['ir.http']._url_for(TRACKING_URL), 'myndaris_order_tracking'))
        return controllers
