from odoo import api, fields, models


class MyndarisQuizStat(models.Model):
    """ Totals of each day. Nothing about the visitor is kept, nor which answers were chosen together. """
    _name = 'myndaris.quiz.stat'
    _description = "Product Quiz Statistics"
    _order = 'date desc, id desc'

    quiz_id = fields.Many2one(
        'myndaris.quiz', string="Quiz", required=True, readonly=True, index=True, ondelete='cascade')
    date = fields.Date(required=True, readonly=True)
    event = fields.Selection(
        [
            ('start', "Quiz started"),
            ('finish', "Quiz finished"),
            ('answer', "Answer chosen"),
            ('product', "Product recommended"),
        ],
        string="What happened", required=True, readonly=True)
    answer_id = fields.Many2one('myndaris.quiz.answer', string="Answer", readonly=True, index=True, ondelete='cascade')
    question_id = fields.Many2one(related='answer_id.question_id', store=True)
    product_id = fields.Many2one('product.template', string="Product", readonly=True, index=True, ondelete='cascade')
    total = fields.Integer("Times", readonly=True)

    @api.model
    def _count(self, quiz, event, field_name=False, records=()):
        """ Add one to the total of today of an event, or of each record of the event. """
        values = {'quiz_id': quiz.id, 'date': fields.Date.today(), 'event': event}
        domain = [(name, '=', value) for name, value in values.items()]
        if not field_name:
            stat = self.search(domain, limit=1) or self.create(values)
            stat.total += 1
            return
        stats = self.search([*domain, (field_name, 'in', records.ids)])
        missing = records - stats[field_name]
        stats |= self.create([{**values, field_name: record.id} for record in missing])
        for stat in stats:
            stat.total += 1
