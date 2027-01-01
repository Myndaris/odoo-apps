from odoo import api, models

# Models whose menu "Actions" has the option to ask for a testimonial.
ASK_MODELS = ('res.partner', 'sale.order', 'account.move', 'project.project')


class IrActionsActions(models.Model):
    _inherit = 'ir.actions.actions'

    @api.model
    def get_bindings(self, model_name):
        """ Add the action to ask for a testimonial. It is done here because the apps of the orders, invoices and
        projects are optional, and they can be installed later. """
        bindings = super().get_bindings(model_name)
        if model_name in ASK_MODELS and self.env.user.has_group('myndaris_testimonials.group_testimonial_user'):
            action = self.env.ref('myndaris_testimonials.testimonial_ask_action', raise_if_not_found=False)
            if action:
                values = action.sudo().read(['name', 'binding_view_types'])[0]
                bindings['action'] = [*bindings.get('action', ()), values]
        return bindings
