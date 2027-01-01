from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class QuickOrderList(models.Model):
    """ Products that a customer orders often. Customers save them in the shop, and the sales team can prepare them. """
    _name = 'myndaris.quick.order.list'
    _description = "Quick Order List"
    _order = 'name, id'

    name = fields.Char(required=True, translate=False)
    partner_id = fields.Many2one(
        'res.partner', string="Customer", required=True, index=True, ondelete='cascade',
        help="Who sees the list in the shop. With a company, mark it as shared so that all its contacts see it.")
    commercial_partner_id = fields.Many2one(
        related='partner_id.commercial_partner_id', string="Company of the Customer", store=True, index=True)
    website_id = fields.Many2one(
        'website', required=True, index=True, ondelete='cascade', default=lambda self: self._default_website_id())
    company_id = fields.Many2one(related='website_id.company_id', store=True)
    is_shared = fields.Boolean(
        string="Shared with the Company", compute='_compute_is_shared', store=True, readonly=False,
        help="All the contacts of the same company see the list and can order it. Only its owner changes it.")
    last_used_date = fields.Date(string="Last Used", default=fields.Date.context_today, copy=False)
    line_ids = fields.One2many('myndaris.quick.order.list.line', 'list_id', string="Products", copy=True)
    line_count = fields.Integer(string="Number of Products", compute='_compute_line_count')

    def _default_website_id(self):
        """ Return the website of the company or, if it does not have one, that of another company of the user. """
        Website = self.env['website']
        return (
            Website.search([('company_id', '=', self.env.company.id)], limit=1)
            or Website.search([('company_id', 'in', self.env.companies.ids)], limit=1)
            or Website.search([], limit=1))

    @api.depends('partner_id')
    def _compute_is_shared(self):
        for order_list in self:
            # Nobody signs in as the company itself: without sharing it, nobody would see the list.
            partner = order_list.partner_id
            order_list.is_shared = order_list.is_shared or partner.is_company or bool(partner.child_ids)

    @api.depends('line_ids')
    def _compute_line_count(self):
        counts = dict(self.env['myndaris.quick.order.list.line']._read_group(
            [('list_id', 'in', self.ids)], ['list_id'], ['__count']))
        for order_list in self:
            order_list.line_count = counts.get(order_list, 0) if order_list.ids else len(order_list.line_ids)

    @api.model
    def _get_customer_domain(self, website):
        """ Return the domain of the lists that the signed-in customer sees in the shop. """
        partner = self.env.user.partner_id
        return [
            ('website_id', '=', website.id), '|', ('partner_id', '=', partner.id),
            '&', ('is_shared', '=', True), ('commercial_partner_id', '=', partner.commercial_partner_id.id)]

    def _get_shop_values(self):
        """ Return what the shop page shows of each list. """
        partner = self.env.user.partner_id
        return [{
            'id': order_list.id,
            'name': order_list.name,
            'count_text': _("Products: %s", order_list.line_count),
            'is_mine': order_list.partner_id == partner,
            'is_shared': order_list.is_shared,
            # sudo: customers cannot read the other contacts of their company.
            'owner': '' if order_list.partner_id == partner else order_list.sudo().partner_id.name or '',
        } for order_list in self]

    @api.autovacuum
    def _gc_unused_lists(self):
        for website in self.env['website'].search([('myndaris_quick_order_list_months', '>', 0)]):
            limit = fields.Date.today() - relativedelta(months=website.myndaris_quick_order_list_months)
            self.search([('website_id', '=', website.id), ('last_used_date', '<', limit)]).unlink()


class QuickOrderListLine(models.Model):
    _name = 'myndaris.quick.order.list.line'
    _description = "Product of a Quick Order List"
    _order = 'list_id, sequence, id'

    list_id = fields.Many2one('myndaris.quick.order.list', required=True, index=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    product_id = fields.Many2one(
        'product.product', string="Product", required=True, index=True, ondelete='cascade',
        domain=[('sale_ok', '=', True)])
    name = fields.Char(
        string="Description", compute='_compute_name', store=True, readonly=False,
        help="What the customer reads if the product is not in the shop any more.")
    allowed_uom_ids = fields.Many2many('uom.uom', compute='_compute_allowed_uom_ids')
    uom_id = fields.Many2one(
        'uom.uom', string="Unit", domain="[('id', 'in', allowed_uom_ids)]", ondelete='set null',
        help="Empty: the usual unit of the product.")
    quantity = fields.Integer(default=1, required=True)

    @api.depends('product_id')
    def _compute_name(self):
        for line in self:
            line.name = line.product_id.display_name

    @api.depends('product_id')
    def _compute_allowed_uom_ids(self):
        for line in self:
            line.allowed_uom_ids = line.product_id.uom_id | line.product_id.uom_ids

    @api.constrains('quantity')
    def _check_quantity(self):
        if any(line.quantity < 1 for line in self):
            raise ValidationError(_("The quantities of the order lists must be 1 or more."))
