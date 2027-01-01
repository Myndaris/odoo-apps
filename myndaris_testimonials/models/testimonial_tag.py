from random import randint

from odoo import fields, models


class TestimonialTag(models.Model):
    _name = 'myndaris.testimonial.tag'
    _description = "Testimonial Tag"
    _order = 'sequence, name, id'

    name = fields.Char(required=True, translate=True)
    sequence = fields.Integer(default=10)
    color = fields.Integer(default=lambda self: randint(1, 11))
