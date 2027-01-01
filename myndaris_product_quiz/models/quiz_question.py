from odoo import api, fields, models


class MyndarisQuizQuestion(models.Model):
    _name = 'myndaris.quiz.question'
    _description = "Product Quiz Question"
    _order = 'sequence, id'

    quiz_id = fields.Many2one('myndaris.quiz', string="Quiz", required=True, index=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    name = fields.Char("Question", required=True, translate=True, copy=True)
    description = fields.Char("Help text", translate=True, help="Optional text below the question.")
    multiple = fields.Boolean("Several answers", help="Let the visitor choose more than one answer.")
    answer_ids = fields.One2many('myndaris.quiz.answer', 'question_id', string="Answers", copy=True)
    answer_summary = fields.Char("Summary of the answers", compute='_compute_answer_summary')

    @api.depends('answer_ids.name')
    def _compute_answer_summary(self):
        for question in self:
            question.answer_summary = " · ".join(name for name in question.answer_ids.mapped('name') if name)
