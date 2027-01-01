from odoo import http
from odoo.http import request


def sitemap_allergens(env, rule, qs):
    """The page of each premises, only while it is public."""
    for site in env['myndaris.food.site']._get_public_sites(env['website'].get_current_website()):
        loc = site._get_allergen_path()
        if not qs or qs.lower() in loc:
            yield {'loc': loc}


class FoodAllergenPage(http.Controller):

    @http.route(
        ['/food-allergens', '/food-allergens/<string:site_slug>'], type='http', auth='public', website=True, methods=['GET'],
        sitemap=sitemap_allergens)
    def allergen_page(self, site_slug=None, **kwargs):
        """The dishes of some premises and their allergens."""
        sites = request.env['myndaris.food.site']._get_public_sites(request.website)
        if site_slug is None:
            if not sites:
                raise request.not_found()
            if len(sites) > 1:
                return request.render('myndaris_food_safety.allergen_sites', {'food_sites': sites})
            return request.redirect(sites._get_allergen_path())
        # Printed QR codes keep working if the premises change their name: only the number counts
        site_id = request.env['ir.http']._unslug(site_slug)[1]
        site = sites.filtered(lambda s: s.id == site_id)
        if not site:
            raise request.not_found()

        # sudo: visitors have no access to the records. Only what is published is read.
        allergens = request.env['myndaris.food.allergen'].sudo().search([])
        chosen = {int(value) for value in request.httprequest.args.getlist('without') if value.isdecimal() and len(value) < 10}
        without = allergens.filtered(lambda allergen: allergen.id in chosen)
        dishes = site._get_published_dishes()
        hidden = dishes.filtered(lambda dish: (dish.allergen_ids | dish.trace_ids) & without)
        groups = [
            (category.name, dishes.filtered(lambda dish, category=category: dish.category_id == category))
            for category in dishes.category_id.sorted()]
        uncategorized = dishes.filtered(lambda dish: not dish.category_id)
        if uncategorized:
            groups.append((False, uncategorized))
        return request.render('myndaris_food_safety.allergen_page', {
            'food_site': site,
            'allergens': allergens,
            'without': without,
            'dishes': dishes,
            # They are sent hidden: the visitor can change the filter without loading the page again
            'hidden': hidden,
            'dish_groups': groups,
            'last_check': max(dishes.filtered('checked_date').mapped('checked_date'), default=None),
        })
