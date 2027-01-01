from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged

from .common import ProductQuizMixin


@tagged('-at_install', 'post_install')
class TestProductQuiz(ProductQuizMixin, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._create_shop()
        cls.quiz = cls._create_plant_quiz()
        cls.public_user = cls.env.ref('base.public_user')

    def _rank(self, *names, quiz=None):
        """ Return the names of the products for a visitor who chooses these answers. """
        quiz = (quiz or self.quiz).with_user(self.public_user).sudo()
        return quiz._rank_products(
            self._answers(quiz, *names), self.website.with_user(self.public_user))[0].mapped('name')

    def test_points(self):
        self.assertEqual(self._rank("Plenty of sun", "Very little"), ["Cactus", "Sunflower", "Fern"])
        self.assertEqual(self._rank("Every day"), [])
        # With the same points, the order of the shop. The subcategories count as their category.
        self.assertEqual(self._rank("Plenty of sun", "Every day"), ["Cactus", "Sunflower"])

    def test_excluded_products(self):
        rule = self._answers(self.quiz, "Very little").rule_ids
        rule.product_ids = self.sunflower
        self.assertEqual(self._rank("Shade", "Very little"), ["Fern", "Cactus"], "The sunflower is left out")

    def test_negative_points(self):
        self._answers(self.quiz, "Every day").rule_ids = [self._rule(products=self.cactus, points=-3)]
        self.assertEqual(self._rank("Plenty of sun", "Every day"), ["Sunflower"])

    def test_tag_of_a_variant(self):
        self.sunflower.product_variant_id.additional_product_tag_ids = self.easy
        self.assertEqual(self._rank("Very little"), ["Cactus", "Sunflower", "Fern"])

    def test_only_products_of_the_shop(self):
        self.assertNotIn("Draft plant", self._rank("Very little"))
        self.cactus.sale_ok = False
        self.assertEqual(self._rank("Very little"), ["Fern"])
        self.fern.website_id = self.env['website'].create({'name': "Another website"})
        self.assertEqual(self._rank("Very little"), [])
        # Neither for the employees, who can see the products that are not published.
        products = self.quiz._rank_products(self._answers(self.quiz, "Very little"), self.website)[0]
        self.assertNotIn(self.draft, products)

    def test_reasons(self):
        self._answers(self.quiz, "Plenty of sun").reason = "It loves the sun"
        answers = self._answers(self.quiz, "Plenty of sun", "Very little")
        reasons = self.quiz._rank_products(answers, self.website)[1]
        self.assertEqual(
            self.quiz._get_reasons(reasons[self.cactus.id]), ["It loves the sun", "Because you chose “Very little”."])
        self.assertEqual(self.quiz._get_reasons(reasons[self.sunflower.id]), ["It loves the sun"])

    def test_jumps(self):
        self.quiz.question_ids = [fields.Command.create({
            'name': "Do you have pets?",
            'sequence': 9,
            'answer_ids': [fields.Command.create({'name': name}) for name in ("Pets", "No pets")],
        })]
        light, time, pets = self.quiz.question_ids.sorted()
        sun, shade = light.answer_ids
        self.assertEqual([question['remaining'] for question in self.quiz._get_question_values()], [3, 2, 1])

        sun.write({'next_step': 'jump', 'next_question_id': pets.id})
        shade.next_step = 'end'
        values = self.quiz._get_question_values()
        self.assertEqual([answer['next_id'] for answer in values[0]['answers']], [pets.id, 0])
        self.assertEqual(values[0]['remaining'], 2)
        self.assertTrue(self.quiz._is_finished_with(shade))
        self.assertTrue(self.quiz._is_finished_with(sun + pets.answer_ids[0]))
        self.assertFalse(self.quiz._is_finished_with(sun))
        self.assertFalse(self.quiz._is_finished_with(sun + time.answer_ids[0]))
        self.assertFalse(self.quiz._is_finished_with(sun + pets.answer_ids), "Only one answer to each question")
        pets.multiple = True
        self.assertTrue(self.quiz._is_finished_with(sun + pets.answer_ids))

        # A question that is deleted later does not stop the quiz.
        pets.unlink()
        answer = self.quiz._get_question_values()[0]['answers'][0]
        self.assertEqual((answer['next_id'], answer['is_jump']), (time.id, False))

    def test_jumps_only_go_forward(self):
        light, time = self.quiz.question_ids
        with self.assertRaises(ValidationError):
            self.quiz.question_ids = [fields.Command.update(time.id, {'answer_ids': [
                fields.Command.update(time.answer_ids[0].id, {'next_step': 'jump', 'next_question_id': light.id})]})]
        light.answer_ids[0].write({'next_step': 'jump', 'next_question_id': time.id})
        with self.assertRaises(ValidationError):
            self.quiz.question_ids = [
                fields.Command.update(light.id, {'sequence': 5}), fields.Command.update(time.id, {'sequence': 1})]

    def test_questions_without_answers_are_skipped(self):
        self.assertFalse(self.quiz.setup_warning)
        self.quiz.question_ids = [fields.Command.create({'name': "Unfinished", 'sequence': -1})]
        self.assertEqual(len(self.quiz._get_question_values()), 2)
        self.assertIn("Unfinished", self.quiz.setup_warning)

    def test_warning_without_recommendations(self):
        quiz = self._create_quiz([("Light?", {"Sun": [], "Shade": [self._rule(products=self.fern, effect='exclude')]})])
        self.assertIn("No answer recommends a product yet", quiz.setup_warning)

    def test_constraints(self):
        with self.assertRaises(ValidationError):
            self.quiz.max_products = 7
        with self.assertRaises(ValidationError):
            self._create_quiz([("Light?", {"Sun": []})])
        answer = self._answers(self.quiz, "Every day")
        with self.assertRaises(ValidationError):
            answer.rule_ids = [self._rule(products=self.fern, points=0)]
        with self.assertRaises(ValidationError):
            answer.rule_ids = [self._rule(points=1)]

    def test_copy(self):
        light, time = self.quiz.question_ids
        light.answer_ids[1].write({'next_step': 'jump', 'next_question_id': time.id})
        # A question that is created later and shown first.
        self.quiz.question_ids = [fields.Command.create({
            'name': "Indoors?",
            'sequence': -1,
            'answer_ids': [
                fields.Command.create({'name': "Yes", 'next_step': 'jump', 'next_question_id': time.id}),
                fields.Command.create({'name': "No"}),
            ],
        })]
        self.quiz.invalidate_recordset()
        copy = self.quiz.copy()
        copy.invalidate_recordset()
        self.assertEqual(copy.name, "Which plant suits you? (copy)")
        self.assertEqual(copy.question_ids.mapped('name'), self.quiz.question_ids.mapped('name'))
        self.assertEqual(copy.question_ids[0].answer_ids[0].next_question_id, copy.question_ids[2])
        self.assertEqual(copy.question_ids[1].answer_ids[1].next_question_id, copy.question_ids[2])
        self.assertEqual(copy.question_ids.answer_ids.rule_ids.product_ids, self.cactus + self.fern)
        self.assertFalse(copy.is_published)

    def test_example(self):
        quiz_id = self.env['myndaris.quiz'].create_from_editor("My quiz")
        quiz = self.env['myndaris.quiz'].browse(quiz_id)
        self.assertFalse(quiz.is_published)
        self.assertFalse(quiz.setup_warning)
        quiz.is_published = True
        # Also in a shop without products.
        self.env['product.template'].search([('is_published', '=', True)]).is_published = False
        action = self.env['myndaris.quiz'].action_create_example()
        self.assertTrue(self.env['myndaris.quiz'].browse(action['res_id']).question_ids.answer_ids)

    def test_example_of_another_website(self):
        """ The example has the products of the website that is being edited. """
        website = self.env['website'].create({'name': "Another website"})
        self.env['product.template'].search([('is_published', '=', True)]).website_id = self.website
        products = self._create_product("Rose", 9, sequence=1) + self._create_product("Tulip", 7, sequence=2)
        products.website_id = website
        Quiz = self.env['myndaris.quiz'].with_context(website_id=website.id)
        quiz = Quiz.browse(Quiz.create_from_editor("My quiz"))
        self.assertEqual(quiz.question_ids.answer_ids.rule_ids.product_ids, products)

    def test_statistics(self):
        Stat = self.env['myndaris.quiz.stat']
        answers = self._answers(self.quiz, "Shade", "Very little")
        for _i in range(4):
            Stat._count(self.quiz, 'start')
        for _i in range(3):
            Stat._count(self.quiz, 'finish')
            Stat._count(self.quiz, 'answer', 'answer_id', answers)
            Stat._count(self.quiz, 'product', 'product_id', self.fern + self.cactus)
        self.assertEqual(len(self.quiz.stat_ids), 6, "One total for each thing and day")
        self.quiz.stat_ids[0].date -= timedelta(days=1)
        Stat._count(self.quiz, 'start')
        self.quiz.invalidate_recordset()
        self.assertEqual((self.quiz.start_count, self.quiz.finish_count), (5, 3))
        self.assertAlmostEqual(self.quiz.finish_rate, 0.6)
        self.assertEqual(answers.mapped('chosen_count'), [3, 3])
        self.assertEqual(self._answers(self.quiz, "Plenty of sun").chosen_count, 0)
        self.assertEqual(
            self.quiz.stat_ids.filtered('answer_id').question_id, self.quiz.question_ids)
        self.quiz.action_reset_stats()
        self.assertFalse(self.quiz.stat_ids)

    def test_access(self):
        editor = new_test_user(
            self.env, login='quiz_editor', groups='base.group_user,website.group_website_restricted_editor')
        quiz = self.quiz.with_user(editor)
        quiz.question_ids.answer_ids[0].reason = "It loves the sun"
        self.assertFalse(quiz.setup_warning)
        with self.assertRaises(AccessError):
            self.env['myndaris.quiz.stat'].with_user(editor).create({
                'quiz_id': quiz.id, 'date': '2026-01-01', 'event': 'start', 'total': 1000})
        for user in (self.public_user, new_test_user(self.env, login='quiz_user', groups='base.group_user')):
            with self.assertRaises(AccessError):
                self.quiz.with_user(user).read(['name'])

    def test_companies(self):
        company = self.env['res.company'].create({'name': "Another company"})
        website = self.env['website'].create({'name': "Another website", 'company_id': company.id})
        self.quiz.website_id = website
        editor = new_test_user(
            self.env, login='quiz_editor', groups='base.group_user,website.group_website_restricted_editor')
        for records in (self.quiz, self.quiz.question_ids, self.quiz.question_ids.answer_ids):
            with self.assertRaises(AccessError):
                records.with_user(editor).read(['name'])
