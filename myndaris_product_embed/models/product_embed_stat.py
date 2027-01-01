from odoo import api, fields, models
from odoo.tools import SQL


class ProductEmbedStat(models.Model):
    """ One line per day, embed and product with the visits that its cards have sent to the shop.

    They are only totals: nothing about the visitor is stored.
    """
    _name = 'myndaris.product.embed.stat'
    _description = "Product Embed Statistics"
    _order = 'date desc, id desc'
    _rec_name = 'date'
    _log_access = False

    embed_id = fields.Many2one(
        'myndaris.product.embed', string="Product Embed", required=True, readonly=True, ondelete='cascade')
    product_tmpl_id = fields.Many2one(
        'product.template', string="Product", required=True, readonly=True, ondelete='cascade', index=True)
    reference = fields.Char(
        string="Partner Reference", readonly=True,
        help="The reference that the embed had on that day.")
    date = fields.Date(required=True, readonly=True)
    total = fields.Integer(string="Visits", required=True, readonly=True)

    def init(self):
        self.env.cr.execute(SQL(
            "CREATE UNIQUE INDEX IF NOT EXISTS myndaris_product_embed_stat_day_uniq "
            "ON myndaris_product_embed_stat (embed_id, product_tmpl_id, date, COALESCE(reference, ''))"))

    @api.model
    def _count(self, embed, product):
        """ Add a visit to the product page. """
        # In a single statement: several visitors can click in the same second.
        self.env.cr.execute(SQL(
            """
            INSERT INTO myndaris_product_embed_stat (embed_id, product_tmpl_id, reference, date, total)
                 VALUES (%(embed)s, %(product)s, %(reference)s, %(date)s, 1)
            ON CONFLICT (embed_id, product_tmpl_id, date, COALESCE(reference, ''))
              DO UPDATE SET total = myndaris_product_embed_stat.total + 1
            """,
            embed=embed.id,
            product=product.id,
            reference=embed.reference or None,
            date=embed._get_today(),
        ))
        self.invalidate_model(['total'])
