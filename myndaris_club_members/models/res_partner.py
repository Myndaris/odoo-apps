from odoo import api, fields, models

# They only describe the contact, so they disappear with it
IGNORED_MODELS = ('mail.', 'bus.', 'discuss.', 'privacy.', 'ir.', 'res.partner', 'website.visitor', 'myndaris.club.')


class ResPartner(models.Model):
    _inherit = 'res.partner'

    myndaris_club_member_ids = fields.One2many(
        comodel_name='myndaris.club.member', inverse_name='partner_id', string="Memberships",
        groups='myndaris_club_members.group_club_user')

    def action_open_myndaris_club_member(self):
        self.ensure_one()
        members = self.myndaris_club_member_ids
        action = {
            'type': 'ir.actions.act_window',
            'name': self.env._("Membership"),
            'res_model': 'myndaris.club.member',
            'view_mode': 'list,form',
            'domain': [('id', 'in', members.ids)],
        }
        if len(members) == 1:
            action.update(view_mode='form', res_id=members.id)
        return action

    def _is_myndaris_club_contact_used(self):
        """Whether anything needs this contact: other members, invoices, users, sales..."""
        self.ensure_one()
        # sudo: every document counts, also the ones that the current user cannot see
        partner = self.sudo().with_context(active_test=False)
        if partner.child_ids or partner.parent_id:
            return True
        if partner.env['myndaris.club.member'].search_count([
            '|', '|', ('partner_id', '=', partner.id), ('guardian_id', '=', partner.id), ('payer_id', '=', partner.id),
        ], limit=1):
            return True
        if any(
            partner.env[model_name].search_count([('payer_id', '=', partner.id)], limit=1)
            for model_name in ('myndaris.club.family', 'myndaris.club.fee')
        ):
            return True
        return any(
            partner.env[model_name].search_count([(field_name, '=', partner.id)], limit=1)
            for model_name, field_name in self._get_myndaris_club_contact_fields()
        )

    @api.model
    def _get_myndaris_club_contact_fields(self):
        """The fields of the other models that point to a contact, as (model, field)."""
        return [
            (model_name, field.name)
            for model_name, model in self.env.items()
            if model._auto and not model._abstract and not model._transient
            and not model_name.startswith(IGNORED_MODELS)
            for field in model._fields.values()
            if field.type == 'many2one' and field.comodel_name == 'res.partner' and field.store and not field.related
        ]
