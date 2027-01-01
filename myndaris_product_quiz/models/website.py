from odoo import fields, models


class Website(models.Model):
    _inherit = 'website'

    myndaris_quiz_credit = fields.Boolean("Credit in the product quizzes")
