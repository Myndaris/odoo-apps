from odoo import fields, models

# From the best one to the worst one
SHORTAGES = ('', 'backorder', 'out_of_stock')


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    myndaris_dt_mode = fields.Selection(
        selection=[
            ('auto', "The same as its category"),
            ('days', "Own preparation days"),
            ('text', "Own text, without dates"),
            ('none', "Show nothing"),
        ],
        string="Dispatch Message",
        default='auto',
        required=True,
        help="What the shop says about the dispatch of this product. If its category does not say"
             " anything either, it is what the dispatch timetable says. With \"Show nothing\", the carts"
             " with this product do not show any date either.",
    )
    myndaris_dt_days = fields.Integer(
        string="Preparation Days",
        help="Dispatch days needed before the order can leave. With 0, it leaves with the next dispatch.")
    myndaris_dt_text = fields.Char(
        string="Dispatch Text",
        translate=True,
        help="Shown in the shop instead of the dates. For example, for a product that is made to order"
             " or that is collected in the store.")

    _sql_constraints = [
        ('myndaris_dt_positive_days', 'CHECK(myndaris_dt_days >= 0)',
         "The preparation days cannot be negative."),
    ]

    def _myndaris_dt_get_rule(self, timetable):
        """Return what the shop says about the dispatch of this product.

        :return: the mode (`days`, `text` or `none`), the preparation days and the text
        :rtype: tuple(str, int, str)
        """
        self.ensure_one()
        template = self.sudo()
        rule = template
        if rule.myndaris_dt_mode == 'auto':
            rule = template.categ_id
            while rule and rule.myndaris_dt_mode == 'auto':
                rule = rule.parent_id
        if rule:
            return rule.myndaris_dt_mode, rule.myndaris_dt_days, rule.myndaris_dt_text or ''

        days = timetable.preparation_days
        if timetable.use_customer_lead and timetable.has_customer_lead:
            days = template.with_company(timetable.company_id).sale_delay or days
        return 'days', days, ''

    def _myndaris_dt_is_shipped(self):
        self.ensure_one()
        if self.type == 'combo':
            products = self.sudo().combo_ids.combo_item_ids.product_id
            return any(product.type == 'consu' for product in products)
        return self.type == 'consu'

    def _myndaris_dt_get_shortage(self, product, website, quantity=1):
        """Return whether there is not enough stock to send this quantity of a variant.

        Only the products whose stock is tracked can run out. In a combo, the customer chooses one product
        of each group, so the best one of the group counts.

        :param product: the variant, or an empty recordset if it is not known
        :return: `backorder` if it can be bought anyway, `out_of_stock` if it cannot, or an empty text
        """
        self.ensure_one()
        # These fields belong to Website Stock.
        if 'allow_out_of_stock_order' not in self._fields:
            return ''
        if self.type == 'combo':
            shortages = [
                min((
                    item.product_id.product_tmpl_id._myndaris_dt_get_shortage(
                        item.product_id, website, quantity)
                    for item in combo.combo_item_ids
                ), key=SHORTAGES.index, default='')
                for combo in self.sudo().combo_ids
            ]
            return max(shortages, key=SHORTAGES.index, default='')
        if not product or not self.is_storable:
            return ''
        if website._get_product_available_qty(product.sudo()) >= quantity:
            return ''
        return 'backorder' if self.allow_out_of_stock_order else 'out_of_stock'

    def _myndaris_dt_get_combo_days(self, timetable):
        """Return the preparation days that the products of a combo need: in each group, the ones of the
        fastest product that can be chosen.

        :return: None if all the products of a group are without dates
        """
        self.ensure_one()
        combo_days = 0
        for combo in self.sudo().combo_ids:
            rules = [
                product.product_tmpl_id._myndaris_dt_get_rule(timetable)
                for product in combo.combo_item_ids.product_id
                if product.type == 'consu'
            ]
            group_days = [days for mode, days, _text in rules if mode == 'days']
            if rules and not group_days:
                return None
            combo_days = max(combo_days, min(group_days, default=0))
        return combo_days

    def _myndaris_dt_get_status(self, timetable, shortage=''):
        """Return what can be said about the dispatch of this product.

        :param str shortage: result of `_myndaris_dt_get_shortage`
        :return: see `myndaris.dispatch.timetable._render_status`
        """
        self.ensure_one()
        mode, days, text = self._myndaris_dt_get_rule(timetable)
        if mode == 'none':
            return {'kind': 'hidden'}
        if mode == 'text':
            return {'kind': 'text', 'text': text}
        if not self._myndaris_dt_is_shipped():
            return {'kind': 'service'}
        if self.type == 'combo':
            combo_days = self._myndaris_dt_get_combo_days(timetable)
            if combo_days is None:
                return {'kind': 'hidden'}
            days = max(days, combo_days)
        return timetable._get_stock_status(days, shortage)

    def _myndaris_dt_render(self, website, product=None, quantity=1):
        """Return the dispatch message of the product page, which can be empty.

        :param product: the variant that is chosen, if it exists
        :param float quantity: the quantity that is chosen, in the unit of the product
        """
        self.ensure_one()
        timetable = website._myndaris_dt_get_timetable()
        if not timetable.on_product_page:
            return ''
        product = product or self.env['product.product']
        cart = website._myndaris_dt_get_cart().sudo()
        country, state = website._myndaris_dt_get_destination(cart)
        status = self._myndaris_dt_get_status(
            timetable, self._myndaris_dt_get_shortage(product, website, quantity))
        if status['kind'] == 'ship' and cart.carrier_id.delivery_type == 'in_store':
            # The customer has chosen to collect the order.
            status = {'kind': 'pickup'}
        return timetable._render_status(
            status,
            website=website,
            country=country,
            state=state,
            order=cart or None,
            attributes={
                'data-dt-template': self.id,
                'data-dt-product': product.id or None,
                'data-dt-quantity': quantity,
            },
        )
