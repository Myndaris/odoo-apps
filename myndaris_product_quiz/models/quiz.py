from collections import defaultdict

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.fields import Command, Domain
from odoo.tools import format_list

MAX_PRODUCTS = 6
# How many products of the ranking are checked to find some that can be bought now.
MAX_CHECKED_PRODUCTS = 60
MAX_REASONS = 3


class MyndarisQuiz(models.Model):
    _name = 'myndaris.quiz'
    _description = "Product Quiz"
    _inherit = ['website.seo.metadata', 'website.published.multi.mixin']
    _order = 'id desc'

    name = fields.Char("Title", required=True, translate=True)
    description = fields.Text("Introduction", translate=True, help="Shown before the first question.")
    image = fields.Image("Cover picture", max_width=1280, max_height=1280)
    question_ids = fields.One2many('myndaris.quiz.question', 'quiz_id', string="Questions", copy=True)

    result_title = fields.Char("Title of the result", translate=True)
    result_text = fields.Text("Text of the result", translate=True, help="Shown above the recommended products.")
    max_products = fields.Integer("Products to recommend", default=3, required=True, help="From 1 to 6.")
    show_reasons = fields.Boolean("Explain why each product is recommended", default=True)
    show_price = fields.Boolean("Show the price", default=True)
    show_cart = fields.Boolean(
        "Show the \"Add to Cart\" button", default=True,
        help="Only for the products that can be bought without choosing a size, a color or another option.")
    show_share = fields.Boolean("Let visitors share their result", default=True)
    fallback_product_ids = fields.Many2many(
        'product.template', 'myndaris_quiz_fallback_product_rel', 'quiz_id', 'product_id',
        string="Products if nothing matches", domain="[('sale_ok', '=', True)]")
    fallback_text = fields.Text("Text if nothing matches", translate=True)

    setup_warning = fields.Text(compute='_compute_setup_warning')
    stat_ids = fields.One2many('myndaris.quiz.stat', 'quiz_id', string="Statistics")
    start_count = fields.Integer("Started", compute='_compute_stat_counts')
    finish_count = fields.Integer("Finished", compute='_compute_stat_counts')
    finish_rate = fields.Float("Finished (%)", compute='_compute_stat_counts')

    # === COMPUTES AND CONSTRAINTS === #

    @api.depends('name', 'seo_name')
    def _compute_website_url(self):
        super()._compute_website_url()
        for quiz in self:
            if quiz.id:
                quiz.website_url = '/quiz/%s' % self.env['ir.http']._slug(quiz)

    @api.depends('question_ids.answer_ids.rule_ids.effect')
    def _compute_setup_warning(self):
        for quiz in self:
            warnings = [
                _("The question \"%s\" has no answers, so it is not shown.", question.name)
                for question in quiz.question_ids if question.name and not question.answer_ids
            ]
            if quiz.question_ids and 'add' not in quiz.question_ids.answer_ids.rule_ids.mapped('effect'):
                warnings.append(_(
                    "No answer recommends a product yet. Open a question, open its answers and choose "
                    "the products, the categories or the tags that suit the people who choose them."))
            quiz.setup_warning = '\n'.join(warnings)

    @api.depends('stat_ids')
    def _compute_stat_counts(self):
        totals = {
            (quiz.id, event): total
            for quiz, event, total in self.env['myndaris.quiz.stat']._read_group(
                [('quiz_id', 'in', self.ids), ('event', 'in', ('start', 'finish'))],
                ['quiz_id', 'event'], ['total:sum'])
        }
        for quiz in self:
            quiz.start_count = totals.get((quiz._origin.id, 'start'), 0)
            quiz.finish_count = totals.get((quiz._origin.id, 'finish'), 0)
            quiz.finish_rate = quiz.finish_count / quiz.start_count if quiz.start_count else 0

    @api.constrains('max_products')
    def _check_max_products(self):
        if any(not 1 <= quiz.max_products <= MAX_PRODUCTS for quiz in self):
            raise ValidationError(_("The quiz can recommend from 1 to %s products.", MAX_PRODUCTS))

    @api.constrains('is_published', 'question_ids')
    def _check_questions(self):
        for quiz in self:
            if quiz.is_published and not any(len(question.answer_ids) > 1 for question in quiz.question_ids):
                raise ValidationError(_("Write at least one question with two answers before publishing the quiz."))

    @api.constrains('question_ids')
    def _check_jumps(self):
        for quiz in self:
            questions = quiz.question_ids.sorted()
            for position, question in enumerate(questions):
                for answer in question.answer_ids.filtered(lambda answer: answer.next_step == 'jump'):
                    if answer.next_question_id and answer.next_question_id not in questions[position + 1:]:
                        raise ValidationError(_(
                            "The answer \"%(answer)s\" of the question \"%(question)s\" can only go to a "
                            "later question of the same quiz.", answer=answer.name, question=question.name))

    # === CRUD METHODS === #

    def copy_data(self, default=None):
        vals_list = super().copy_data(default=default)
        if 'name' not in (default or {}):
            for quiz, vals in zip(self, vals_list):
                vals['name'] = _("%s (copy)", quiz.name)
        return vals_list

    def copy(self, default=None):
        new_quizzes = super().copy(default)
        for quiz, new_quiz in zip(self, new_quizzes):
            # The answers of the copy must lead to its own questions. The lines are copied in the
            # order of their ids, whatever the order in which they are shown.
            new_questions = dict(zip(quiz.question_ids.sorted('id'), new_quiz.question_ids.sorted('id')))
            for question, new_question in new_questions.items():
                for answer, new_answer in zip(question.answer_ids.sorted('id'), new_question.answer_ids.sorted('id')):
                    if answer.next_question_id:
                        new_answer.next_question_id = new_questions.get(answer.next_question_id)
        return new_quizzes

    # === ACTIONS === #

    def action_view_visits(self):
        return self._get_stat_action('quiz_stat_action_visits')

    def action_view_answers(self):
        return self._get_stat_action('quiz_stat_action_answers')

    def action_view_products(self):
        return self._get_stat_action('quiz_stat_action_products')

    def _get_stat_action(self, xml_id):
        self.ensure_one()
        action = self.env['ir.actions.actions']._for_xml_id(f'myndaris_product_quiz.{xml_id}')
        action['domain'] = [('quiz_id', '=', self.id)]
        return action

    def action_reset_stats(self):
        self.stat_ids.unlink()

    def action_create_example(self):
        """ Create a quiz with the products of the shop, to see how everything works. """
        quiz = self._create_example(_("Which product suits you?"))
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': quiz.id,
            'view_mode': 'form',
        }

    @api.model
    def create_from_editor(self, name):
        """ Create a quiz from the website editor. It is not published until it has its own questions. """
        return self._create_example(name).id

    @api.model
    def _create_example(self, name):
        website = (
            self.env.website
            or self.env['website'].browse(self.env.context.get('host_id'))
            or self.env.ref('base.default_website'))
        Product = self.env['product.template']
        domain = Domain(website.sale_product_domain()) & Domain('is_published', '=', True)
        products = Product.search(domain, order='website_sequence, id', limit=4)
        categories = [category for category, in Product._read_group(
            domain & Domain('public_categ_ids', '!=', False), ['public_categ_ids'], limit=4)]
        questions = []
        if len(categories) > 1:
            questions.append((_("What are you looking for?"), [{
                'name': category.name,
                'rule_ids': [Command.create({'points': 2, 'category_ids': [Command.link(category.id)]})],
            } for category in categories]))
        if len(products) > 1:
            questions.append((_("Which one catches your eye?"), [{
                'name': product.name,
                'image': product.image_1024,
                'rule_ids': [Command.create({'points': 3, 'product_ids': [Command.link(product.id)]})],
            } for product in products]))
        if not questions:
            questions.append((_("What are you looking for?"), [
                {'name': _("Something for me")}, {'name': _("A gift")}]))
        return self.create({
            'name': name,
            'description': _("Answer a few questions and we will show you the products that suit you best."),
            'question_ids': [Command.create({
                'name': question,
                'sequence': sequence,
                'answer_ids': [Command.create(answer) for answer in answers],
            }) for sequence, (question, answers) in enumerate(questions)],
        })

    # === QUESTIONS === #

    def _get_questions(self):
        """ Return the questions that can be asked, in order. """
        return self.question_ids.filtered('answer_ids')

    @api.model
    def _get_next_question(self, questions, question, answers):
        """ Return the question that follows these answers to `question`, or none if the quiz ends.

        The quiz only goes forward, so it always ends.
        """
        following = questions[questions.ids.index(question.id) + 1:]
        for answer in answers:
            if answer.next_step == 'end':
                return questions.browse()
            if answer.next_step == 'jump' and answer.next_question_id in following:
                return answer.next_question_id
        return following[:1]

    def _get_question_values(self):
        """ Return what the browser needs to go through the quiz. The points stay on the server. """
        questions = self._get_questions()
        # How many questions are left at most from each one, for the progress bar.
        remaining = {}
        values = []
        for question in reversed(questions):
            answers = []
            for answer in question.answer_ids:
                next_question = self._get_next_question(questions, question, answer)
                answers.append({
                    'id': answer.id,
                    'name': answer.name,
                    'image_url': answer._get_image_url(),
                    'next_id': next_question.id or 0,
                    # The question to go to may have been deleted.
                    'is_jump': answer.next_step == 'end' or (
                        answer.next_step == 'jump' and answer.next_question_id == next_question),
                })
            remaining[question.id] = 1 + max(remaining.get(answer['next_id'], 0) for answer in answers)
            values.insert(0, {
                'id': question.id,
                'name': question.name,
                'description': question.description,
                'multiple': question.multiple,
                'remaining': remaining[question.id],
                'has_images': any(answer['image_url'] for answer in answers),
                'next_id': self._get_next_question(questions, question, question.answer_ids.browse()).id or 0,
                'answers': answers,
            })
        return values

    def _get_answers(self, answer_ids):
        """ Return the answers of this quiz among these ids, in the order of the quiz. """
        chosen = {answer_id for answer_id in answer_ids if type(answer_id) is int}
        return self.question_ids.answer_ids.filtered(lambda answer: answer.id in chosen)

    def _is_finished_with(self, answers):
        """ Return whether these are the answers of somebody who has gone through the whole quiz. """
        questions = self._get_questions()
        question = questions[:1]
        path = answers.browse()
        while question:
            question_answers = answers & question.answer_ids
            if not question_answers or (len(question_answers) > 1 and not question.multiple):
                return False
            path |= question_answers
            question = self._get_next_question(questions, question, question_answers)
        return bool(path) and path == answers

    # === RECOMMENDATION === #

    def _rank_products(self, answers, website):
        """ Add up the points of the answers.

        :return: the products of the shop with points, the best ones first; a dict with the answers
            that recommend each one, by id of product; and the ids of the products left out
        """
        self.ensure_one()
        # The quiz is read as the system user, but the products with the rights of the visitor.
        Product = self.env(su=False)['product.template']
        shop_domain = self._get_shop_domain(website)
        points = defaultdict(int)
        reasons = defaultdict(answers.browse)
        excluded_ids = set()
        for rule in answers.rule_ids:
            product_ids = Product.search(shop_domain & rule._get_product_domain()).ids
            if rule.effect == 'exclude':
                excluded_ids.update(product_ids)
                continue
            for product_id in product_ids:
                points[product_id] += rule.points
                if rule.points > 0:
                    reasons[product_id] |= rule.answer_id
        product_ids = [
            product_id for product_id, total in points.items() if total > 0 and product_id not in excluded_ids]
        # With the same points, the order of the shop.
        products = Product.search([('id', 'in', product_ids)], order='website_sequence, id')
        return products.sorted(lambda product: -points[product.id]), reasons, excluded_ids

    @api.model
    def _get_shop_domain(self, website):
        # The domain of the shop also has the products that are not published if an employee visits it.
        return Domain(website.sale_product_domain()) & Domain('is_published', '=', True)

    def _get_recommended_products(self, products):
        """ Keep the best ones. Those that cannot be bought now, such as the ones out of stock, are
        only recommended if there is nothing else. """
        available = products.browse()
        checked = products[:MAX_CHECKED_PRODUCTS]
        for product in checked:
            if product._website_show_quick_add():
                available |= product
                if len(available) == self.max_products:
                    break
        return available or checked[:self.max_products]

    def _get_fallback_products(self, website, excluded_ids):
        """ Return the products to show if nothing matches, except the ones that the answers leave out. """
        product_ids = [product_id for product_id in self.fallback_product_ids.ids if product_id not in excluded_ids]
        domain = self._get_shop_domain(website) & Domain('id', 'in', product_ids)
        products = self.env(su=False)['product.template'].search(domain, order='website_sequence, id')
        return self._get_recommended_products(products)

    def _get_reasons(self, answers):
        """ Return the texts that explain why these answers lead to a product. """
        reasons = [answer.reason for answer in answers if answer.reason][:MAX_REASONS]
        names = [_("“%s”", answer.name) for answer in answers if not answer.reason][:MAX_REASONS]
        if names:
            reasons.append(_("Because you chose %s.", format_list(self.env, names)))
        return reasons

    # === PUBLIC PAGES === #

    def _is_visible_on(self, website):
        """ Return whether the visitors of the website can see the quiz. """
        self.ensure_one()
        return self.is_published and (not self.website_id or self.website_id == website)

    def _get_image_url(self):
        if not self.image:
            return False
        return f'/myndaris_quiz/image/quiz/{self.id}?unique={int(self.write_date.timestamp())}'

    def _default_website_meta(self):
        meta = super()._default_website_meta()
        if self.description:
            meta['default_meta_description'] = self.description
            meta['default_opengraph']['og:description'] = self.description
            meta['default_twitter']['twitter:description'] = self.description
        # sudo: visitors have no access to the quizzes.
        image_url = self.sudo()._get_image_url()
        if image_url:
            meta['default_opengraph']['og:image'] = image_url
            meta['default_twitter']['twitter:image'] = image_url
        answers_param = self.env.context.get('myndaris_quiz_answers')
        if answers_param:
            # Without the answers, the address of a shared result leads to the start of the quiz.
            meta['default_opengraph']['og:url'] += f'?a={answers_param}'
            title = f"{self._get_shared_title()} | {meta['default_opengraph']['og:site_name']}"
            meta['default_opengraph']['og:title'] = title
            meta['default_twitter']['twitter:title'] = title
        return meta

    def _get_shared_title(self):
        return _("My result: %s", self.name)
