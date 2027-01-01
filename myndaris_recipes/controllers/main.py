from urllib.parse import quote, urlencode

from odoo import _, http
from odoo.http import request
from odoo.tools.json import scriptsafe as json_scriptsafe
from odoo.tools.translate import LazyTranslate

_lt = LazyTranslate(__name__)

RECIPES_PER_PAGE = 12
MAX_MINUTES = (15, 30, 60, 120)
MAX_SEARCH_WORDS = 6


class Recipes(http.Controller):

    def _sitemap_recipes(env, rule, qs):  # noqa: B902 - Odoo calls it without a controller
        domain = env['website'].get_current_website()._get_myndaris_recipes_domain()
        # sudo: the rules of the visitors are already in the domain.
        recipes = env['myndaris.recipe'].sudo().search(domain)
        categories = recipes.category_ids
        slug = env['ir.http']._slug
        pages = [{'loc': '/recipes'}] if recipes else []
        pages += [{'loc': f'/recipes/category/{slug(category)}'} for category in categories]
        pages += [{'loc': recipe.website_url, 'lastmod': recipe.write_date.date()} for recipe in recipes]
        for page in pages:
            if not qs or qs.lower() in page['loc'].lower():
                yield page

    def _get_visible_domain(self, website, is_editor):
        """ Visitors see the published recipes of the website, and its editors also see the others. """
        if is_editor:
            return [('website_id', 'in', (False, website.id))]
        return website._get_myndaris_recipes_domain()

    def _get_search_domain(self, search):
        """ Every word must be in the name, in the summary or in one of the ingredients. """
        domain = []
        for word in search.split()[:MAX_SEARCH_WORDS]:
            domain += ['|', '|', ('name', 'ilike', word), ('summary', 'ilike', word),
                       ('ingredient_ids.name', 'ilike', word)]
        return domain

    @http.route([
        '/recipes',
        '/recipes/page/<int:page>',
        '/recipes/category/<model("myndaris.recipe.category"):category>',
        '/recipes/category/<model("myndaris.recipe.category"):category>/page/<int:page>',
    ], type='http', auth='public', website=True, readonly=True,
        sitemap=_sitemap_recipes, list_as_website_content=_lt("Recipes"))
    def myndaris_recipes(self, category=None, page=1, search='', difficulty='', time='', diet='', **kwargs):
        website = request.website
        Recipe = request.env['myndaris.recipe']
        is_editor = request.env.user.has_group('website.group_website_designer')
        visible = self._get_visible_domain(website, is_editor)
        categories = request.env['myndaris.recipe.category'].search([('recipe_ids', 'any', visible)])
        diets = request.env['myndaris.recipe.diet'].search([('recipe_ids', 'any', visible)])
        difficulties = Recipe._fields['difficulty']._description_selection(request.env)

        # What the visitor chose. Anything that is not one of the options is ignored.
        search = search.strip()[:100]
        difficulty = difficulty if difficulty in dict(difficulties) else ''
        time = time if time in map(str, MAX_MINUTES) else ''
        diet = diet if diet in map(str, diets.ids) else ''
        filters = {key: value for key, value in {
            'search': search, 'difficulty': difficulty, 'time': time, 'diet': diet}.items() if value}

        domain = visible + self._get_search_domain(search)
        if category:
            domain.append(('category_ids', 'in', category.ids))
        if difficulty:
            domain.append(('difficulty', '=', difficulty))
        if time:
            domain += [('total_time', '>', 0), ('total_time', '<=', int(time))]
        if diet:
            domain.append(('diet_ids', 'in', [int(diet)]))

        slug = request.env['ir.http']._slug
        category_urls = {item.id: f'/recipes/category/{slug(item)}' for item in categories | (category or categories.browse())}
        url = category_urls[category.id] if category else '/recipes'
        total = Recipe.search_count(domain)
        pager = website.pager(url=url, total=total, page=page, step=RECIPES_PER_PAGE, url_args=filters)
        recipes = Recipe.search(domain, limit=RECIPES_PER_PAGE, offset=pager['offset'])
        query = f'?{urlencode(filters)}' if filters else ''
        return request.render('myndaris_recipes.recipes', {
            **({'main_object': category} if category else {}),
            'additional_title': category.name if category else _("Recipes"),
            'recipes': recipes,
            'recipes_total': total,
            'has_recipes': bool(recipes) or bool(Recipe.search_count(visible, limit=1)),
            'category': category,
            'categories': categories,
            'category_urls': category_urls,
            'diets': diets,
            'difficulties': difficulties,
            'times': [(str(minutes), Recipe._format_minutes(minutes)) for minutes in MAX_MINUTES],
            'filters': filters,
            'filters_query': query,
            'filters_url': url,
            'pager': pager,
            'is_recipe_editor': is_editor,
            'recipes_data': self._to_json([self._get_list_data(recipes, website)]) if recipes else False,
        })

    @http.route('/recipes/<model("myndaris.recipe"):recipe>', type='http', auth='public', website=True,
                readonly=True, sitemap=False)
    def myndaris_recipe(self, recipe, **kwargs):
        website = request.website
        is_editor = request.env.user.has_group('website.group_website_designer')
        if not recipe.filtered_domain(self._get_visible_domain(website, is_editor)):
            raise request.not_found()
        url = self._get_absolute_url(website)
        category = recipe.category_ids[:1]
        category_url = category and f"/recipes/category/{request.env['ir.http']._slug(category)}"
        return request.render('myndaris_recipes.recipe', {
            'main_object': recipe,
            'recipe': recipe,
            'recipe_url': url,
            'category': category,
            'category_url': category_url,
            'ingredient_groups': recipe._get_ingredient_groups(),
            'nutrition': recipe._get_nutrition(),
            'products': recipe._get_shop_products(website),
            'related': recipe._get_related(website),
            'share_links': self._get_share_links(recipe, url, website),
            'is_recipe_editor': is_editor,
            'recipe_data': self._to_json([
                recipe._get_structured_data(url, website),
                self._get_breadcrumb_data(recipe, url, category, category_url, website),
            ]),
        })

    def _get_share_links(self, recipe, url, website):
        """ Return plain links: nothing of these services is loaded in the page. """
        name, address = quote(recipe.name, safe=''), quote(url, safe='')
        links = [
            ('whatsapp', "WhatsApp", f'https://wa.me/?text={name}%20{address}'),
            ('facebook', "Facebook", f'https://www.facebook.com/sharer/sharer.php?u={address}'),
            ('twitter', "X", f'https://twitter.com/intent/tweet?text={name}&url={address}'),
        ]
        if recipe.image_128:
            image = quote(website.get_base_url() + website.image_url(recipe, 'image_1024'), safe='')
            links.append(('pinterest', "Pinterest", 'https://pinterest.com/pin/create/button/'
                          f'?url={address}&media={image}&description={name}'))
        return links + [('envelope', _("Email"), f'mailto:?subject={name}&body={address}')]

    # === DATA FOR SEARCH ENGINES === #

    def _to_json(self, items):
        return json_scriptsafe.dumps({'@context': 'https://schema.org', '@graph': items}, ensure_ascii=False)

    def _get_absolute_url(self, website, path=None):
        """ Return the public address of a page of the website, by default the one that is being visited. """
        return request.env['ir.http']._url_localized(
            url=path, lang_code=request.lang.code, canonical_domain=website.get_base_url())

    def _get_list_data(self, recipes, website):
        return {
            '@type': 'ItemList',
            'itemListElement': [{
                '@type': 'ListItem',
                'position': position,
                'url': self._get_absolute_url(website, recipe.website_url),
            } for position, recipe in enumerate(recipes, start=1)],
        }

    def _get_breadcrumb_data(self, recipe, url, category, category_url, website):
        levels = [(_("Recipes"), self._get_absolute_url(website, '/recipes'))]
        if category:
            levels.append((category.name, self._get_absolute_url(website, category_url)))
        levels.append((recipe.name, url))
        return {
            '@type': 'BreadcrumbList',
            'itemListElement': [
                {'@type': 'ListItem', 'position': position, 'name': name, 'item': item}
                for position, (name, item) in enumerate(levels, start=1)
            ],
        }
