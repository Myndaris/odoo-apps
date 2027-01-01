from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

QUICK_ORDER_URL = '/shop/quick-order'
MAX_LINES_LIMIT = 1000


class Website(models.Model):
    _inherit = 'website'

    myndaris_quick_order_access = fields.Selection(
        [
            ('everybody', "Everybody"),
            ('signed_in', "Signed-in customers"),
            ('tag', "Only customers with a tag"),
            ('nobody', "Nobody: the page is switched off"),
        ], string="Who Can Use the Quick Order Page", default='everybody', required=True)
    myndaris_quick_order_tag_ids = fields.Many2many(
        'res.partner.category', 'website_myndaris_quick_order_tag_rel', 'website_id', 'category_id',
        string="Tags of the Quick Order Customers",
        help="The tag can be in the contact or in its company. The tags below the chosen ones also count.")
    myndaris_quick_order_category_ids = fields.Many2many(
        'product.public.category', 'website_myndaris_quick_order_category_rel', 'website_id', 'category_id',
        string="Shop Categories of the Quick Order Page",
        help="Empty: all the published products. Otherwise, only those of these categories and the ones below them.")
    myndaris_quick_order_menu = fields.Boolean(string="Quick Order Link in the Menu", default=True)
    myndaris_quick_order_cart_link = fields.Boolean(string="Quick Order Link in the Cart", default=True)
    myndaris_quick_order_max_lines = fields.Integer(string="Maximum Lines of a Quick Order", default=300)
    myndaris_quick_order_list_months = fields.Integer(
        string="Months to Keep the Unused Order Lists", default=24,
        help="The saved lists that nobody has used for this time are deleted automatically. 0 to keep them.")
    myndaris_quick_order_credit = fields.Boolean(
        string="Show a small 'Powered by Myndaris' link under the quick order page")

    @api.constrains('myndaris_quick_order_max_lines', 'myndaris_quick_order_list_months')
    def _check_myndaris_quick_order_numbers(self):
        for website in self:
            if not 1 <= website.myndaris_quick_order_max_lines <= MAX_LINES_LIMIT:
                raise ValidationError(_(
                    "The maximum lines of a quick order must be between 1 and %s.", MAX_LINES_LIMIT))
            if website.myndaris_quick_order_list_months < 0:
                raise ValidationError(_("The months to keep the order lists cannot be negative."))

    def write(self, vals):
        result = super().write(vals)
        if any(name.startswith('myndaris_quick_order_') or name == 'ecommerce_access' for name in vals):
            # The pages that visitors receive from the cache contain the menu.
            self.env.registry.clear_cache('templates')
        return result

    def is_menu_cache_disabled(self):
        """ The customers share the same menu in the cache, but with tags only some of them have the link. """
        return super().is_menu_cache_disabled() or (
            self.myndaris_quick_order_access == 'tag' and self.myndaris_quick_order_menu)

    def _get_myndaris_quick_order_access(self):
        """ Return 'allowed', 'sign_in' if the visitor has to sign in first, or 'refused'. """
        self.ensure_one()
        access = self.myndaris_quick_order_access
        if access == 'nobody':
            return 'refused'
        if self.env.user.has_group('website.group_website_restricted_editor'):
            return 'allowed'
        if self.env.user._is_public():
            return 'allowed' if access == 'everybody' and self.has_ecommerce_access() else 'sign_in'
        if access == 'tag':
            # sudo: customers cannot read their tags.
            partner = self.env.user.partner_id.sudo()
            tags = partner.category_id | partner.commercial_partner_id.category_id
            allowed = self.sudo().myndaris_quick_order_tag_ids
            if not tags.filtered_domain([('id', 'child_of', allowed.ids)]):
                return 'refused'
        return 'allowed'

    def get_suggested_controllers(self):
        controllers = super().get_suggested_controllers()
        controllers.append((
            _("Quick order"), self.env['ir.http']._url_for(QUICK_ORDER_URL), 'myndaris_quick_order'))
        return controllers
