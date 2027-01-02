from odoo import fields, models


class ProductCategory(models.Model):
    _inherit = 'product.category'

    myndaris_dt_mode = fields.Selection(
        selection=[
            ('auto', "The same as its parent category"),
            ('days', "Own preparation days"),
            ('text', "Own text, without dates"),
            ('none', "Show nothing"),
        ],
        string="Dispatch Message",
        default='auto',
        required=True,
        help="What the shop says about the dispatch of these products. Without a parent category, it is"
             " what the dispatch timetable says. With \"Show nothing\", the carts with one of these"
             " products do not show any date either.",
    )
    myndaris_dt_days = fields.Integer(
        string="Preparation Days",
        help="Dispatch days needed before the order can leave. With 0, it leaves with the next dispatch.")
    myndaris_dt_text = fields.Char(
        string="Dispatch Text", translate=True, help="Shown in the shop instead of the dates.")

    _sql_constraints = [
        ('myndaris_dt_positive_days', 'CHECK(myndaris_dt_days >= 0)',
         "The preparation days cannot be negative."),
    ]
