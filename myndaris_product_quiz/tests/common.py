from odoo.fields import Command


class ProductQuizMixin:
    _test_user_groups = None

    @classmethod
    def _create_shop(cls):
        """ A small shop: two plants for the sun, one for the shade and one that is not published. """
        cls.website = cls.env.ref('base.default_website')
        cls.website.ecommerce_access = 'everyone'
        cls.category = cls.env['product.public.category'].create({'name': "Outdoor plants"})
        cls.subcategory = cls.env['product.public.category'].create({
            'name': "Balcony plants", 'parent_id': cls.category.id})
        cls.easy = cls.env['product.tag'].create({'name': "Easy care"})
        cls.cactus = cls._create_product("Cactus", 12, sequence=1, tags=cls.easy)
        cls.sunflower = cls._create_product("Sunflower", 8, sequence=2, categories=cls.subcategory)
        cls.fern = cls._create_product("Fern", 15, sequence=3, tags=cls.easy)
        cls.draft = cls._create_product("Draft plant", 5, sequence=0, tags=cls.easy, is_published=False)

    @classmethod
    def _create_product(cls, name, price, sequence, categories=(), tags=(), **values):
        return cls.env['product.template'].create({
            'name': name,
            'list_price': price,
            'type': 'consu',
            'taxes_id': False,
            'is_published': True,
            'website_sequence': sequence,
            'public_categ_ids': [Command.link(category.id) for category in categories],
            'product_tag_ids': [Command.link(tag.id) for tag in tags],
            **values,
        })

    @classmethod
    def _rule(cls, products=(), categories=(), tags=(), **values):
        return Command.create({
            'product_ids': [Command.link(product.id) for product in products],
            'category_ids': [Command.link(category.id) for category in categories],
            'tag_ids': [Command.link(tag.id) for tag in tags],
            **values,
        })

    @classmethod
    def _create_quiz(cls, questions, **values):
        """ :param questions: list of (question, {answer: list of rules}) """
        return cls.env['myndaris.quiz'].create({
            'name': "Which plant suits you?",
            'question_ids': [Command.create({
                'name': question,
                'sequence': sequence,
                'answer_ids': [Command.create({'name': name, 'rule_ids': rules}) for name, rules in answers.items()],
            }) for sequence, (question, answers) in enumerate(questions)],
            'is_published': True,
            **values,
        })

    @classmethod
    def _create_plant_quiz(cls, **values):
        return cls._create_quiz([
            ("How much light is there?", {
                "Plenty of sun": [cls._rule(products=cls.cactus, categories=cls.category, points=3)],
                "Shade": [cls._rule(products=cls.fern, points=3), cls._rule(categories=cls.category, effect='exclude')],
            }),
            ("How much time do you have?", {
                "Very little": [cls._rule(tags=cls.easy, points=1)],
                "Every day": [],
            }),
        ], **values)

    @classmethod
    def _answers(cls, quiz, *names):
        return quiz.question_ids.answer_ids.filtered(lambda answer: answer.name in names)
