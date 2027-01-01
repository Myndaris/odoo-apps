from odoo import models


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    def action_myndaris_food_create_dishes(self):
        """Create a dish, still to be checked, for each chosen product that does not have one."""
        Dish = self.env['myndaris.food.dish'].with_context(active_test=False)
        company = self.env.company
        existing = Dish.search([('product_tmpl_id', 'in', self.ids), ('company_id', '=', company.id)])
        dishes = existing
        for product in self - existing.product_tmpl_id:
            dish = Dish.create({'name': product.name, 'product_tmpl_id': product.id, 'company_id': company.id})
            for lang, _name in self.env['res.lang'].get_installed():
                dish.with_context(lang=lang).name = product.with_context(lang=lang).name
            dishes += dish
        action = self.env['ir.actions.act_window']._for_xml_id('myndaris_food_safety.action_food_dish')
        return {**action, 'domain': [('id', 'in', dishes.ids)], 'context': {}}
