from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools.misc import split_every

# Above this number of variants, the prices are recorded by the scheduled action
# (triggered at once) instead of during the user's own operation.
MAX_IMMEDIATE_VARIANTS = 100
BATCH_SIZE = 500
RETENTION_DAYS = 730
# Interruptions up to this long do not count as the end of a reduction.
TOLERANCE = timedelta(days=1)


class PriceHistory(models.Model):
    _name = 'myndaris.price.history'
    _description = "Online Price History"
    _rec_name = 'product_tmpl_id'
    _order = 'date_start desc, id desc'

    product_id = fields.Many2one(
        'product.product', string="Product Variant", ondelete='cascade',
        help="Empty for the price of a product whose variants are created on demand, without the"
             " extra prices of its attributes.")
    product_tmpl_id = fields.Many2one(
        'product.template', string="Product", required=True, index=True, ondelete='cascade')
    website_id = fields.Many2one(
        'website', string="Website", required=True, index=True, ondelete='cascade')
    company_id = fields.Many2one(
        related='website_id.company_id', string="Company", store=True, index=True)
    pricelist_id = fields.Many2one(
        'product.pricelist', string="Pricelist", index=True, ondelete='cascade',
        help="Empty when the website sells without pricelists.")
    currency_id = fields.Many2one('res.currency', string="Currency", required=True)
    price = fields.Float(
        string="Price", required=True, aggregator='min',
        help="Price of one unit, with the taxes included or excluded as in the product or pricelist.")
    discount = fields.Float(
        string="Discount (%)", aggregator=None,
        help="Discount of the pricelist rule that is shown to the customers.")
    is_reduced = fields.Boolean(
        string="Announced Reduction",
        help="The shop showed this price as a reduction, with a higher price crossed out.")
    is_public = fields.Boolean(
        string="Public Price",
        help="Any visitor could get this price: its pricelist could be chosen in the shop or was the"
             " default one. The prices of the other pricelists are only shown to their customers.")
    date_start = fields.Datetime(string="Applied From", required=True, index=True)
    date_end = fields.Datetime(string="Applied Until", help="Empty for the current price.")

    # The shop reads the last prices of some variants in one pricelist. This index also serves
    # the searches by variant: `product_id` needs no index of its own.
    _product_id_idx = models.Index("(product_id, website_id, pricelist_id, date_end)")

    @api.ondelete(at_uninstall=False)
    def _unlink_except_current(self):
        if any(not entry.date_end for entry in self):
            raise UserError(self.env._(
                "You cannot delete the current price of a product. Only past prices recorded by"
                " mistake can be deleted."
            ))

    # === PRODUCTS === #

    # A product whose variants are created on demand (dynamic attributes) has prices in the shop
    # before it has any variant: its lines belong to the template, and have no variant.

    def _get_product(self):
        """Return the variant of the line, or the template if the line has no variant."""
        self.ensure_one()
        return self.product_id or self.product_tmpl_id

    @api.model
    def _get_products_domain(self, products):
        """Return the domain of the lines of some variants or templates."""
        if products._name == 'product.template':
            return [('product_id', '=', False), ('product_tmpl_id', 'in', products.ids)]
        return [('product_id', 'in', products.ids)]

    @api.model
    def _get_product_values(self, product):
        if product._name == 'product.template':
            return {'product_id': False, 'product_tmpl_id': product.id}
        return {'product_id': product.id, 'product_tmpl_id': product.product_tmpl_id.id}

    # === RECORDING === #

    @api.model
    def _get_now(self):
        """Time of the transaction, so that several changes saved together count as one."""
        return self.env.cr.now().replace(microsecond=0)

    @api.model
    def _schedule_recording(self, at=None):
        """Run the scheduled action as soon as possible, or at the given moments."""
        # sudo: users who edit prices have no access to the scheduled actions.
        cron = self.env.ref(
            'myndaris_lowest_price.ir_cron_record_prices', raise_if_not_found=False)
        if cron:
            cron.sudo()._trigger(at=at)

    @api.model
    def _record_changes(self, products):
        """Record the prices of variants or templates after a change made by a user."""
        if self.env.context.get('myndaris_skip_price_recording'):
            return  # the variants are being saved: they record their prices at the end
        if len(products) > MAX_IMMEDIATE_VARIANTS:
            self._schedule_recording()
        elif products:
            self._record(products)

    @api.model
    def _cron_record_prices(self):
        self._record_all(commit=True)

    @api.model
    def _record_all(self, commit=False):
        """Record the current prices of every product sold online."""
        # sudo: the history covers all the products of all the websites.
        history = self.sudo()
        published_domain = [('is_published', '=', True), ('sale_ok', '=', True)]
        batches = []
        for products, field_name, domain in (
            (
                history.env['product.product'].search(published_domain),
                'product_id', [('product_id', '!=', False)],
            ),
            (
                history.env['product.template'].search([
                    *published_domain,
                    ('attribute_line_ids.attribute_id.create_variant', '=', 'dynamic'),
                ]),
                'product_tmpl_id', [('product_id', '=', False)],
            ),
        ):
            recorded = history._read_group([('date_end', '=', False), *domain], [field_name])
            product_ids = sorted({*products.ids, *(product.id for (product,) in recorded)})
            batches += [
                products.browse(batch_ids) for batch_ids in split_every(BATCH_SIZE, product_ids)]
        if not batches:
            history._get_websites()  # the history starts now, even with an empty shop
        Cron = self.env['ir.cron']
        if commit:
            Cron._commit_progress(remaining=sum(len(products) for products in batches))
        for products in batches:
            history._record(products.exists())
            if commit:
                Cron._commit_progress(len(products))
                self.env.invalidate_all()

    @api.model
    def _get_websites(self):
        websites = self.env['website'].sudo().search([])
        new_websites = websites.filtered(lambda website: not website.myndaris_price_history_start)
        if new_websites:
            new_websites.myndaris_price_history_start = self._get_now()
        return websites

    @api.model
    def _record(self, products):
        """Compare the current prices of the given products with the history and add the changes.

        Every website and pricelist has its own history. A line is open (no end date) while its
        price is applied. Products that are not sold on a website have no open line there.

        :param products: variants, or templates (only those with variants created on demand count)
        """
        # sudo: prices are recorded whoever changes them, and nobody can write the history by hand.
        history = self.sudo()
        now = self._get_now()
        ended_ids, new_values = [], []
        for website in history._get_websites():
            open_ids = {}
            for entry in history.search([
                ('website_id', '=', website.id),
                *history._get_products_domain(products),
                ('date_end', '=', False),
            ]):
                key = (entry._get_product().id, entry.pricelist_id.id)
                open_ids.setdefault(key, []).append(entry.id)

            sold_products = website._myndaris_filter_sold_products(products)
            pricelists = website._myndaris_get_recorded_pricelists()
            public_pricelists = website._myndaris_get_public_pricelists(pricelists)
            for pricelist in pricelists:
                is_public = pricelist in public_pricelists
                price_infos = website._myndaris_get_price_infos(sold_products, pricelist)
                for product_id, price_info in price_infos.items():
                    if price_info['hidden']:
                        continue
                    entry_ids = open_ids.pop((product_id, pricelist.id), [])
                    entry = history.browse(entry_ids[:1])
                    ended_ids += entry_ids[1:]
                    # A price that becomes public, or stops being it, needs a new line: the history
                    # tells since when any visitor could get it.
                    if (
                        entry and entry.is_public == is_public
                        and entry._has_same_price(price_info)
                    ):
                        continue
                    values = {
                        'currency_id': price_info['currency'].id,
                        'price': price_info['price'],
                        'discount': price_info['discount'],
                        'is_reduced': price_info['is_reduced'],
                        'is_public': is_public,
                    }
                    if entry and entry.date_start >= now:
                        # Changed again in the same operation: the first price was never applied.
                        entry.write(values)
                        continue
                    ended_ids += entry.ids
                    new_values.append({
                        **values,
                        **history._get_product_values(sold_products.browse(product_id)),
                        'website_id': website.id,
                        'pricelist_id': pricelist.id,
                        'date_start': now,
                    })
            for entry_ids in open_ids.values():
                ended_ids += entry_ids

        ended = history.browse(ended_ids)
        ended.write({'date_end': now})
        ended.filtered(lambda entry: entry.date_start >= now).unlink()
        history.create(new_values)

    def _has_same_price(self, price_info):
        self.ensure_one()
        return (
            self.currency_id == price_info['currency']
            and self.currency_id.compare_amounts(self.price, price_info['price']) == 0
            and self.is_reduced == price_info['is_reduced']
            and abs(self.discount - price_info['discount']) < 0.01
        )

    @api.autovacuum
    def _gc_old_prices(self):
        """Delete the old prices, but none of a product that is still announced as reduced: the shop
        shows the lowest price before the reduction for as long as it lasts."""
        now = self._get_now()
        for website in self.env['website'].search([]):
            reduced = self._read_group([
                ('website_id', '=', website.id),
                ('is_reduced', '=', True),
                '|', ('date_end', '=', False), ('date_end', '>', now - TOLERANCE),
            ], ['product_tmpl_id'])
            self.search([
                ('website_id', '=', website.id),
                ('product_tmpl_id', 'not in', [product.id for (product,) in reduced]),
                ('date_end', '!=', False),
                ('date_end', '<', now - timedelta(days=RETENTION_DAYS)),
            ]).unlink()
