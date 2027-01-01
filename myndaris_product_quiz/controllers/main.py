from urllib.parse import urlencode

from psycopg2.extensions import TransactionRollbackError

from odoo import SUPERUSER_ID, _, fields, http
from odoo.http import request

MAX_ANSWERS = 200
MAX_ID = 2 ** 31 - 1
# Times that the same browser counts in the statistics in one day.
MAX_COUNTED_RUNS = 10
SESSION_KEY = 'myndaris_quiz_runs'


class ProductQuizController(http.Controller):

    # === PAGES === #

    def sitemap_quizzes(env, rule, qs):  # noqa: B902 - Odoo calls it without a controller
        website = env.website
        # sudo: visitors have no access to the quizzes. Only the published ones are listed.
        quizzes = env['myndaris.quiz'].sudo().search([
            ('is_published', '=', True), ('website_id', 'in', [False, website.id])])
        for quiz in quizzes:
            loc = quiz.website_url
            if not qs or qs.lower() in loc:
                yield {'loc': loc, 'lastmod': quiz.write_date.date()}

    @http.route('/quiz/<string:slug>', type='http', auth='public', website=True, sitemap=sitemap_quizzes)
    def quiz_page(self, slug, **kwargs):
        quiz = self._get_quiz(request.env['ir.http']._unslug(slug)[1])
        if not quiz:
            raise request.not_found()
        if slug != request.env['ir.http']._slug(quiz):
            return request.redirect(request.env['ir.http']._url_for(quiz.website_url), code=301)
        return request.render('myndaris_product_quiz.quiz_page', {
            'main_object': quiz,
            **self._get_quiz_values(quiz, is_page=True),
        })

    @http.route('/quiz/<string:slug>/result', type='http', auth='public', website=True, sitemap=False)
    def quiz_result_page(self, slug, a='', **kwargs):
        """ The recommendation for the answers of the address, to share it. """
        quiz = self._get_quiz(request.env['ir.http']._unslug(slug)[1])
        if not quiz:
            raise request.not_found()
        answers = quiz._get_answers([
            int(answer_id) for answer_id in a.split('-')[:MAX_ANSWERS] if answer_id.isdecimal() and len(answer_id) < 12])
        if not answers:
            return request.redirect(request.env['ir.http']._url_for(quiz.website_url))
        response = request.render('myndaris_product_quiz.quiz_result_page', {
            'main_object': quiz.with_context(myndaris_quiz_answers=self._get_answers_param(answers)),
            'additional_title': quiz._get_shared_title(),
            **self._get_quiz_values(quiz, is_page=True),
            **self._get_result_values(quiz, answers),
            'is_shared': True,
        })
        # There can be thousands of combinations of answers with almost the same content.
        response.headers['X-Robots-Tag'] = 'noindex'
        return response

    @http.route(
        '/myndaris_quiz/image/<string:kind>/<int:record_id>', type='http', auth='public', website=True,
        multilang=False, sitemap=False, readonly=True)
    def quiz_image(self, kind, record_id, unique=None, **kwargs):
        # sudo: visitors have no access to the quizzes. Whether they can see this one is checked below.
        if kind == 'quiz':
            record = quiz = self._browse('myndaris.quiz', record_id).sudo()
            field_name = 'image'
        elif kind == 'answer':
            record = self._browse('myndaris.quiz.answer', record_id).sudo()
            quiz = record.quiz_id
            field_name = 'image_512'
        else:
            raise request.not_found()
        if not record or not record[field_name] or not self._get_quiz(quiz.id):
            raise request.not_found()
        stream = request.env['ir.binary']._get_image_stream_from(record, field_name)
        return stream.get_response(immutable=bool(unique))

    # === STEPS OF THE QUIZ === #

    # These routes only accept JSON, which browsers do not let another website send: they need no
    # CSRF token. They change nothing but the anonymous totals.

    @http.route('/myndaris_quiz/content', type='jsonrpc', auth='public', website=True, readonly=True)
    def quiz_content(self, quiz_id, **kwargs):
        """ Return the quiz for a block of the website. """
        quiz = self._get_quiz(quiz_id)
        if quiz:
            return {'html': self._render('quiz_content', self._get_quiz_values(quiz))}
        can_edit = request.env['myndaris.quiz'].has_access('write')
        return {'html': self._render('quiz_missing', {}) if can_edit else ''}

    @http.route('/myndaris_quiz/start', type='jsonrpc', auth='public', website=True)
    def quiz_start(self, quiz_id, **kwargs):
        quiz = self._get_quiz(quiz_id)
        if not quiz or request.env['ir.http'].is_a_bot() or quiz.sudo(False).has_access('write'):
            return False
        today = str(fields.Date.today())
        runs = request.session.get(SESSION_KEY) or {}
        if runs.get('date') != today:
            runs = {'date': today, 'count': 0, 'quiz_ids': []}
        if runs['count'] >= MAX_COUNTED_RUNS or not self._count(quiz, ('start',)):
            return False
        request.session[SESSION_KEY] = {
            'date': today,
            'count': runs['count'] + 1,
            'quiz_ids': sorted({*runs['quiz_ids'], quiz.id}),
        }
        return True

    @http.route('/myndaris_quiz/finish', type='jsonrpc', auth='public', website=True)
    def quiz_finish(self, quiz_id, answer_ids, is_new=True, **kwargs):
        """ Return the recommendation.

        :param is_new: False if the browser only shows again a result that it already had
        """
        quiz = self._get_quiz(quiz_id)
        answers = quiz._get_answers(answer_ids[:MAX_ANSWERS] if isinstance(answer_ids, list) else [])
        if not answers:
            return {'html': False}
        values = self._get_result_values(quiz, answers)
        content = self._render('quiz_result', values)
        runs = request.session.get(SESSION_KEY) or {}
        if is_new and quiz.id in runs.get('quiz_ids', []) and quiz._is_finished_with(answers):
            request.session[SESSION_KEY] = {
                **runs, 'quiz_ids': [run_id for run_id in runs['quiz_ids'] if run_id != quiz.id]}
            events = [('finish',), ('answer', 'answer_id', answers)]
            if not values['is_fallback']:
                events.append(('product', 'product_id', values['products']))
            self._count(quiz, *events)
        return {'html': content}

    # === HELPERS === #

    def _browse(self, model_name, record_id):
        is_valid = type(record_id) is int and 0 < record_id <= MAX_ID
        return request.env[model_name].browse(record_id if is_valid else []).exists()

    def _get_quiz(self, quiz_id):
        """ Return a published quiz of this website, or any quiz that the user can edit. """
        quiz = self._browse('myndaris.quiz', quiz_id)
        # sudo: visitors have no access to the quizzes. They only get what the templates show.
        quiz_sudo = quiz.sudo()
        if quiz and (quiz_sudo._is_visible_on(request.env.website) or quiz.has_access('write')):
            return quiz_sudo
        return quiz_sudo.browse()

    def _count(self, quiz, *events):
        """ Add one to the totals of these events, and return whether they have been counted.

        All the visitors of a day change the same totals. If two of them do it at the same moment, one
        is not counted: the quiz of a visitor must not wait for the statistics, nor fail because of them.
        """
        # sudo: visitors cannot write. Only totals are kept, with nobody as their author.
        Stat = request.env['myndaris.quiz.stat'].with_user(SUPERUSER_ID)
        try:
            with request.env.cr.savepoint():
                for event in events:
                    Stat._count(quiz, *event)
        except TransactionRollbackError:
            return False
        return True

    def _get_answers_param(self, answers):
        """ Return the answers as they are written in the address of a result. """
        return '-'.join(str(answer_id) for answer_id in answers.ids)

    def _render(self, template, values):
        # Without the marks of the website editor.
        Qweb = request.env['ir.qweb'].with_context(inherit_branding=False)
        return Qweb._render(f'myndaris_product_quiz.{template}', {'website': request.env.website, **values})

    def _get_quiz_values(self, quiz, is_page=False):
        questions = quiz._get_question_values()
        return {
            'quiz': quiz,
            'is_page': is_page,
            'is_visible': quiz._is_visible_on(request.env.website),
            'image_url': quiz._get_image_url(),
            'questions': questions,
            'progress_text': _("Question %(current)s of %(total)s", current='{current}', total='{total}'),
            'error_text': _("Your result could not be loaded. Please check your connection and try again."),
            'show_credit': request.env.website.myndaris_quiz_credit,
        }

    def _get_result_values(self, quiz, answers):
        """ Return the values of the template `quiz_result`. """
        website = request.env.website
        result_url = f'{quiz.website_url}/result?a={self._get_answers_param(answers)}'
        values = {
            'quiz': quiz,
            'result_url': request.env['ir.http']._url_for(result_url),
            'login_url': '/web/login?%s' % urlencode({'redirect': result_url}),
            'cart_text': _("Add to Cart"),
            'view_text': _("View Product"),
            'is_shared': False,
            'needs_login': not website.has_ecommerce_access(),
            'is_fallback': False,
            'products': request.env['product.template'],
            'product_values': [],
        }
        if values['needs_login']:
            return values
        ranked, answers_by_product, excluded_ids = quiz._rank_products(answers, website)
        products = quiz._get_recommended_products(ranked)
        if not products:
            values['is_fallback'] = True
            products = quiz._get_fallback_products(website, excluded_ids)
        values['products'] = products
        prices = products._get_sales_prices(request.pricelist, request.fiscal_position, website)
        for product in products:
            price = prices[product.id]['price_reduce']
            old_price = prices[product.id].get('base_price') or 0
            can_buy = (
                quiz.show_cart
                and product.type != 'combo'
                and not product.has_configurable_attributes
                and product._website_show_quick_add()
            )
            values['product_values'].append({
                'product': product,
                'price': price,
                'old_price': old_price if old_price > price else 0,
                'show_price': quiz.show_price and not self._is_price_hidden(product, price),
                'variant_id': can_buy and product._get_first_possible_variant_id(),
                'reasons': quiz._get_reasons(answers_by_product[product.id]) if quiz.show_reasons else [],
            })
        return values

    def _is_price_hidden(self, product, price):
        """ Return whether the shop shows no price for this product. """
        website = request.env.website
        return not price and website.prevent_sale and website._prevent_product_sale(product, True)
