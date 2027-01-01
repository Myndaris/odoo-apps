import base64
from unittest.mock import patch
from urllib.parse import quote

from lxml import html
from psycopg2.errors import SerializationFailure

from odoo.fields import Command
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tools import BinaryBytes

from .common import ProductQuizMixin

PIXEL = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==')


@tagged('-at_install', 'post_install')
class TestProductQuizPublic(ProductQuizMixin, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._create_shop()
        cls.quiz = cls._create_plant_quiz()

    def _call(self, route, quiz=None, headers=None, **params):
        return self.make_jsonrpc_request(
            f'/myndaris_quiz/{route}', {'quiz_id': (self.quiz if quiz is None else quiz).id, **params},
            headers={'User-Agent': 'Mozilla/5.0', **(headers or {})})

    def _finish(self, *names, quiz=None, **params):
        quiz = quiz or self.quiz
        result = self._call('finish', quiz=quiz, answer_ids=self._answers(quiz, *names).ids, **params)
        return html.fromstring('<div>%s</div>' % result['html'])

    def _get_names(self, content):
        return [link.text_content() for link in content.xpath("//h3/a")]

    def _login_as_editor(self):
        new_test_user(
            self.env, login='quiz_editor', password='quiz_editor',
            groups='base.group_user,website.group_website_restricted_editor')
        self.authenticate('quiz_editor', 'quiz_editor')

    def _get_counts(self):
        self.quiz.invalidate_recordset()
        return self.quiz.start_count, self.quiz.finish_count

    def test_page(self):
        self.quiz.question_ids[0].answer_ids[0].name = "Plenty of <b>sun</b>"
        response = self.url_open(self.quiz.website_url)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Plenty of &lt;b&gt;sun&lt;/b&gt;", response.text, "The text must be escaped")
        content = html.fromstring(response.content)
        self.assertEqual(len(content.xpath("//button[@data-answer-id]")), 4)
        self.assertEqual(content.xpath("//h1")[0].text_content(), "Which plant suits you?")
        self.assertNotIn("Cactus", response.text, "What each answer recommends stays on the server")

        # The browser ends the quiz when it finds a zero.
        light, time = self.quiz.question_ids
        self.assertEqual(content.xpath("//div[@data-question-id]/@data-next-id"), [str(time.id), '0'])
        self.assertFalse(content.xpath("//button[@data-answer-id]/@data-next-id"))
        light.answer_ids[1].next_step = 'end'
        content = html.fromstring(self.url_open(self.quiz.website_url).content)
        self.assertEqual(
            content.xpath("//button[@data-next-id='0']/@data-answer-id"), [str(light.answer_ids[1].id)])

        old_url = self.quiz.website_url
        self.quiz.name = "Find your plant"
        response = self.url_open(old_url)
        self.assertTrue(response.url.endswith(self.quiz.website_url))

    def test_unpublished_quiz(self):
        self.quiz.is_published = False
        self.assertEqual(self.url_open(self.quiz.website_url).status_code, 404)
        self.assertFalse(self._call('content')['html'])
        self.assertFalse(self._call('finish', answer_ids=self._answers(self.quiz, "Shade").ids)['html'])
        self._login_as_editor()
        self.assertIn("Only you can see this quiz", self.url_open(self.quiz.website_url).text)
        self.assertIn("choose a quiz", self._call('content', quiz=self.quiz.browse())['html'])

    def test_quiz_of_another_website(self):
        self.quiz.website_id = self.env['website'].create({'name': "Another website"})
        self.assertEqual(self.url_open(self.quiz.website_url).status_code, 404)

    def test_result(self):
        content = self._finish("Plenty of sun", "Very little")
        self.assertEqual(self._get_names(content), ["Cactus", "Sunflower", "Fern"])
        text = content.text_content()
        self.assertIn("Because you chose “Plenty of sun” and “Very little”.", text)
        self.assertEqual(text.count("Best match"), 1)
        self.assertIn("12.00", text)
        self.assertEqual(
            content.xpath("//button[@data-quiz-action='cart']/@data-product-id")[0], str(self.cactus.product_variant_id.id))
        self.assertIn(self.cactus.website_url, content.xpath("//h3/a/@href")[0])

        self.quiz.write({
            'max_products': 1, 'show_price': False, 'show_cart': False, 'show_reasons': False, 'show_share': False,
            'result_title': "Your plant"})
        content = self._finish("Plenty of sun", "Very little")
        self.assertEqual(self._get_names(content), ["Cactus"])
        text = content.text_content()
        self.assertIn("Your plant", text)
        self.assertFalse(content.xpath("//button[@data-quiz-action='cart' or @data-quiz-action='share']"))
        for missing in ("12.00", "Because you chose", "Best match"):
            self.assertNotIn(missing, text)

    def test_price_of_the_pricelist(self):
        self.env.ref('base.group_user')._apply_group(self.env.ref('product.group_product_pricelist'))
        pricelist = self.env['product.pricelist'].create({
            'name': "Everything at half price",
            'website_id': self.website.id,
            'selectable': True,
            'sequence': -1,
            'currency_id': self.website.currency_id.id,
            'item_ids': [Command.create({'compute_price': 'discount', 'price_discount': 50})],
        })
        self.env['product.pricelist'].search([('id', '!=', pricelist.id)]).active = False
        content = self._finish("Shade", "Every day")
        self.assertIn("7.50", content.text_content())
        self.assertIn("15.00", content.xpath("//del")[0].text_content())

    def test_products_with_options_go_to_their_page(self):
        attribute = self.env['product.attribute'].create({
            'name': "Pot", 'value_ids': [Command.create({'name': name}) for name in ("Clay", "Glass")]})
        self.fern.attribute_line_ids = [Command.create({
            'attribute_id': attribute.id, 'value_ids': [Command.set(attribute.value_ids.ids)]})]
        content = self._finish("Shade", "Every day")
        self.assertEqual(self._get_names(content), ["Fern"])
        self.assertFalse(content.xpath("//button[@data-quiz-action='cart']"))

    def test_products_without_price_are_the_last_option(self):
        self.website.write({'prevent_sale': True, 'prevent_sale_for': 'zero_price'})
        self.cactus.list_price = 0
        self.assertEqual(self._get_names(self._finish("Plenty of sun", "Every day")), ["Sunflower"])
        self.sunflower.list_price = 0
        content = self._finish("Plenty of sun", "Every day")
        self.assertEqual(self._get_names(content), ["Cactus", "Sunflower"])
        self.assertNotIn("0.00", content.text_content())
        self.assertFalse(content.xpath("//button[@data-quiz-action='cart']"))

    def test_nothing_matches(self):
        self.cactus.is_published = self.sunflower.is_published = False
        content = self._finish("Plenty of sun", "Every day")
        self.assertIn("No product matches", content.text_content())
        self.assertFalse(self._get_names(content))
        self.quiz.write({'fallback_product_ids': [Command.set((self.fern + self.cactus).ids)], 'result_title': "Your plant"})
        content = self._finish("Plenty of sun", "Every day")
        self.assertIn("No exact match", content.text_content())
        self.assertNotIn("Your plant", content.text_content())
        self.assertEqual(self._get_names(content), ["Fern"])
        self.assertNotIn("Best match", content.text_content())
        self._call('start')
        self._finish("Plenty of sun", "Every day")
        self.assertEqual(self._get_counts(), (1, 1))
        self.assertFalse(self.quiz.stat_ids.product_id, "The quiz has not recommended them")
        self.quiz.fallback_text = "Ask us in the shop"
        self.assertIn("Ask us in the shop", self._finish("Plenty of sun", "Every day").text_content())

    def test_nothing_matches_and_products_left_out(self):
        """ The products that an answer leaves out are not offered as an alternative either. """
        self.quiz.fallback_product_ids = self.sunflower + self.cactus
        self.fern.is_published = False
        self.assertEqual(self._get_names(self._finish("Shade", "Every day")), ["Cactus"])
        self.quiz.fallback_product_ids = self.sunflower
        self.assertIn("No product matches", self._finish("Shade", "Every day").text_content())

    def test_nothing_matches_and_products_without_price(self):
        self.website.write({'prevent_sale': True, 'prevent_sale_for': 'zero_price'})
        self.cactus.list_price = 0
        self.fern.is_published = False
        self.quiz.write({'fallback_product_ids': [Command.set((self.cactus + self.sunflower).ids)], 'max_products': 1})
        self._answers(self.quiz, "Shade").rule_ids.filtered(lambda rule: rule.effect == 'exclude').unlink()
        self.assertEqual(self._get_names(self._finish("Shade", "Every day")), ["Sunflower"])

    def test_shop_only_for_customers(self):
        self.website.ecommerce_access = 'logged_in'
        content = self._finish("Shade", "Every day")
        self.assertFalse(self._get_names(content))
        self.assertIn('/web/login?redirect=', content.xpath("//a/@href")[0])

    def test_shared_result(self):
        answers = self._answers(self.quiz, "Shade", "Every day")
        url = f"{self.quiz.website_url}/result?a={'-'.join(map(str, answers.ids))}"
        response = self.url_open(url)
        content = html.fromstring(response.content)
        self.assertEqual(self._get_names(content), ["Fern"])
        self.assertEqual(response.headers['X-Robots-Tag'], 'noindex')
        # The networks show the shared result, not the start of the quiz.
        self.assertTrue(content.xpath("//meta[@property='og:url']/@content")[0].endswith(url))
        self.assertIn("My result: Which plant suits you?", content.xpath("//meta[@property='og:title']/@content")[0])
        self.assertIn("My result: Which plant suits you?", content.xpath("//title")[0].text_content())
        self.assertEqual(self._get_counts(), (0, 0), "Opening a link is not finishing the quiz")
        for answer_ids in ('', 'abc', '0', "1' OR 1=1", '9' * 5000):
            response = self.url_open(f'{self.quiz.website_url}/result?a={quote(answer_ids)}')
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.url.endswith(self.quiz.website_url), "Wrong links lead to the quiz")

    def test_wrong_answers(self):
        other_quiz = self._create_plant_quiz()
        for answer_ids in (None, "1", [], ["1"], [[1]], [{}], [0], other_quiz.question_ids.answer_ids.ids):
            self.assertFalse(self._call('finish', answer_ids=answer_ids)['html'])
        for quiz_id in (10 ** 6, 10 ** 15):
            self.assertFalse(self._call('content', quiz=self.quiz.browse(quiz_id))['html'])
            self.assertEqual(self.url_open(f'/quiz/plants-{quiz_id}').status_code, 404)

    def test_requests_of_other_pages_are_refused(self):
        """ A form of another website can send neither JSON nor its content type. """
        for content_type in ('text/plain', 'application/x-www-form-urlencoded'):
            response = self.url_open(
                '/myndaris_quiz/start', data='{"params": {}}', headers={'Content-Type': content_type})
            self.assertGreaterEqual(response.status_code, 400)

    def test_statistics(self):
        self._finish("Shade", "Every day")
        self.assertEqual(self._get_counts(), (0, 0), "It has not been started")
        self.assertTrue(self._call('start'))
        self._finish("Shade")
        self.assertEqual(self._get_counts(), (1, 0), "A question is missing")
        self._finish("Shade", "Every day")
        self._finish("Shade", "Every day")
        self.assertEqual(self._get_counts(), (1, 1), "Each run counts once")
        self.assertEqual(self._answers(self.quiz, "Shade").chosen_count, 1)
        self.assertEqual(self.quiz.stat_ids.product_id, self.fern)
        self.assertNotIn(self.env.ref('base.public_user'), self.quiz.stat_ids.create_uid)

        self._call('start')
        self._finish("Shade", "Every day", is_new=False)
        self.assertEqual(self._get_counts(), (2, 1))
        for _i in range(12):
            self._call('start')
        self.assertEqual(self._get_counts()[0], 10, "The same browser only counts ten times a day")

    def test_simultaneous_visitors(self):
        """ The totals never delay the quiz: a visitor who clashes with another one is not counted. """
        Stat = self.registry['myndaris.quiz.stat']
        with patch.object(Stat, '_count', side_effect=SerializationFailure):
            self.assertFalse(self._call('start'))
        self._finish("Shade", "Every day")
        self.assertEqual(self._get_counts(), (0, 0), "Neither the start nor the end")
        self._call('start')
        with patch.object(Stat, '_count', side_effect=SerializationFailure):
            self.assertEqual(self._get_names(self._finish("Shade", "Every day")), ["Fern"])
        self.assertEqual(self._get_counts(), (1, 0))

    def test_robots_and_editors_do_not_count(self):
        self.assertFalse(self._call('start', headers={'User-Agent': 'Googlebot/2.1'}))
        self._login_as_editor()
        self.assertFalse(self._call('start'))
        self.assertEqual(self._get_counts(), (0, 0))

    def test_pictures(self):
        answer = self.quiz.question_ids[0].answer_ids[0]
        self.assertEqual(self.url_open(f'/myndaris_quiz/image/answer/{answer.id}').status_code, 404)
        answer.image = BinaryBytes(PIXEL)
        self.quiz.image = BinaryBytes(PIXEL)
        for image, url in (
            (answer.image_512, answer._get_image_url()), (self.quiz.image, self.quiz._get_image_url()),
        ):
            response = self.url_open(url)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.content, image.content)
            self.assertIn(url.split('?')[0], self.url_open(self.quiz.website_url).text)
        self.assertEqual(self.url_open(f'/myndaris_quiz/image/other/{answer.id}').status_code, 404)
        self.quiz.is_published = False
        self.assertEqual(self.url_open(f'/myndaris_quiz/image/answer/{answer.id}').status_code, 404)

    def test_credit(self):
        url = self.quiz.website_url
        self.assertNotIn('myndaris.com', self.url_open(url).text)
        self.assertNotIn('myndaris.com', self._call('content')['html'])
        self.website.myndaris_quiz_credit = True
        for text in (self.url_open(url).text, self._call('content')['html']):
            self.assertEqual(text.count(
                '<a href="https://myndaris.com/" target="_blank" rel="nofollow noopener">Powered by Myndaris</a>'), 1)

    def test_sitemap(self):
        self.env['ir.attachment'].search([('url', '=like', '/sitemap%')]).unlink()
        hidden = self._create_plant_quiz(is_published=False)
        text = self.url_open('/sitemap.xml').text
        self.assertIn(self.quiz.website_url, text)
        self.assertNotIn(hidden.website_url, text)
