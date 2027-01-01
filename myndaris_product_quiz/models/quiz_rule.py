from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Domain

MAX_POINTS = 100


class MyndarisQuizRule(models.Model):
    _name = 'myndaris.quiz.rule'
    _description = "Product Quiz Rule"
    _order = 'id'

    answer_id = fields.Many2one(
        'myndaris.quiz.answer', string="Answer", required=True, index=True, ondelete='cascade')
    effect = fields.Selection(
        [('add', "Adds points"), ('exclude', "Leaves out")], string="Effect", required=True, default='add')
    points = fields.Integer(
        default=1, help="The products with the most points are recommended. A negative number takes points away.")
    product_ids = fields.Many2many(
        'product.template', 'myndaris_quiz_rule_product_rel', 'rule_id', 'product_id',
        string="Products", domain="[('sale_ok', '=', True)]")
    category_ids = fields.Many2many(
        'product.public.category', 'myndaris_quiz_rule_category_rel', 'rule_id', 'category_id',
        string="Shop categories", help="Their subcategories are included.")
    tag_ids = fields.Many2many(
        'product.tag', 'myndaris_quiz_rule_tag_rel', 'rule_id', 'tag_id', string="Product tags")

    @api.constrains('effect', 'points')
    def _check_points(self):
        for rule in self:
            if rule.effect == 'add' and (not rule.points or abs(rule.points) > MAX_POINTS):
                raise ValidationError(_(
                    "The points of the answer \"%(answer)s\" must be a number from 1 to %(maximum)s, or a "
                    "negative one to take points away.", answer=rule.answer_id.name, maximum=MAX_POINTS))

    @api.constrains('product_ids', 'category_ids', 'tag_ids')
    def _check_targets(self):
        for rule in self:
            if not any(rule._get_targets()):
                raise ValidationError(_(
                    "Choose a product, a category or a tag in all the lines of the answer \"%s\".",
                    rule.answer_id.name))

    def _get_targets(self):
        self.ensure_one()
        return self.product_ids, self.category_ids, self.tag_ids

    def _get_product_domain(self):
        """ Return the domain of the products (templates) of the rule: any of its targets is enough. """
        self.ensure_one()
        domains = []
        if self.product_ids:
            domains.append(Domain('id', 'in', self.product_ids.ids))
        if self.category_ids:
            domains.append(Domain('public_categ_ids', 'child_of', self.category_ids.ids))
        if self.tag_ids:
            domains.append(Domain('product_tag_ids', 'in', self.tag_ids.ids))
            domains.append(Domain('product_variant_ids.additional_product_tag_ids', 'in', self.tag_ids.ids))
        return Domain.OR(domains)
