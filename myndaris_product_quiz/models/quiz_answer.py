from odoo import _, api, fields, models


class MyndarisQuizAnswer(models.Model):
    _name = 'myndaris.quiz.answer'
    _description = "Product Quiz Answer"
    _order = 'sequence, id'

    question_id = fields.Many2one(
        'myndaris.quiz.question', string="Question", required=True, index=True, ondelete='cascade')
    quiz_id = fields.Many2one(related='question_id.quiz_id')
    sequence = fields.Integer(default=10)
    name = fields.Char("Answer", required=True, translate=True, copy=True)
    image = fields.Image("Picture", max_width=1024, max_height=1024)
    image_512 = fields.Image("Picture 512", related='image', max_width=512, max_height=512, store=True)
    reason = fields.Char(
        "Reason in the result", translate=True,
        help="Text shown next to the products that this answer recommends. If it is empty, the "
             "result says \"Because you chose…\" and the answer.")
    next_step = fields.Selection(
        [('next', "Next question"), ('jump', "Another question"), ('end', "Show the result")],
        string="Then go to", required=True, default='next')
    next_question_id = fields.Many2one(
        'myndaris.quiz.question', string="Question to go to", ondelete='set null', copy=False,
        domain="[('quiz_id', '=', quiz_id), ('id', '!=', question_id)]",
        help="Only a later question. Save the quiz to find the ones that you have just written.")
    rule_ids = fields.One2many('myndaris.quiz.rule', 'answer_id', string="What it recommends", copy=True)
    rule_summary = fields.Char("Recommends", compute='_compute_rule_summary')
    chosen_count = fields.Integer("Times chosen", compute='_compute_chosen_count')

    @api.depends('rule_ids.effect', 'rule_ids.points', 'rule_ids.product_ids', 'rule_ids.category_ids', 'rule_ids.tag_ids')
    def _compute_rule_summary(self):
        for answer in self:
            texts = []
            for rule in answer.rule_ids:
                targets = [record.name for records in rule._get_targets() for record in records if record.name]
                if targets:
                    names = ", ".join(targets[:3]) + ("…" if len(targets) > 3 else "")
                    texts.append(
                        _("Not: %s", names) if rule.effect == 'exclude' else f'{names} ({rule.points:+d})')
            answer.rule_summary = " · ".join(texts)

    def _compute_chosen_count(self):
        totals = dict(self.env['myndaris.quiz.stat']._read_group(
            [('answer_id', 'in', self.ids)], ['answer_id'], ['total:sum']))
        for answer in self:
            answer.chosen_count = totals.get(answer._origin, 0)

    def _get_image_url(self):
        if not self.image_512:
            return False
        return f'/myndaris_quiz/image/answer/{self.id}?unique={int(self.write_date.timestamp())}'
