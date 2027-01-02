from odoo import api, fields, models


class PasteChoice(models.Model):
    _name = 'myndaris.paste.choice'
    _description = "Remembered Product of Pasted Lines"
    _order = 'partner_id, text, id'
    _rec_name = 'text'
    _check_company_auto = True

    partner_id = fields.Many2one('res.partner', string="Contact", required=True, index=True, ondelete='cascade')
    document = fields.Selection(
        [('sale', "Quotations"), ('purchase', "Purchase orders")], string="Used in", required=True, default='sale')
    text = fields.Char(string="Text in Their Lists", required=True, help="Reference, barcode or name that this contact uses in the lists that you paste.")
    key = fields.Char(compute='_compute_key', store=True, index=True)
    product_id = fields.Many2one('product.product', string="Your Product", required=True, index=True, ondelete='cascade', check_company=True)
    company_id = fields.Many2one('res.company', string="Company", required=True, index=True, default=lambda self: self.env.company)

    _text_unique = models.Constraint(
        'UNIQUE(company_id, document, partner_id, key)',
        "There is already a product for this text and this contact.",
    )

    @api.depends('text')
    def _compute_key(self):
        for choice in self:
            choice.key = self._get_key(choice.text)

    @api.model
    def _get_key(self, text):
        return ' '.join((text or '').lower().split())

    @api.model
    def _get_products(self, order, document, texts):
        """Products remembered for the contact of an order: {text in lower case: product}."""
        choices = self.search([
            ('company_id', '=', order.company_id.id),
            ('document', '=', document),
            ('partner_id', '=', order.partner_id.commercial_partner_id.id),
            ('key', 'in', [self._get_key(text) for text in texts]),
        ])
        return {choice.key: choice.product_id for choice in choices}

    @api.model
    def _remember(self, order, document, products):
        """Keep {text: product} for the contact of an order, in place of what was remembered before."""
        products = {self._get_key(text): (text, product) for text, product in products.items()}
        partner = order.partner_id.commercial_partner_id
        known = self.search([
            ('company_id', '=', order.company_id.id), ('document', '=', document),
            ('partner_id', '=', partner.id), ('key', 'in', list(products)),
        ])
        for choice in known:
            choice.product_id = products.pop(choice.key)[1]
        self.create([{
            'company_id': order.company_id.id, 'document': document, 'partner_id': partner.id, 'text': text, 'product_id': product.id,
        } for text, product in products.values()])
