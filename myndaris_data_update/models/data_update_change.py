from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import email_normalize

from .data_update_page import ADDRESS_FIELDS


class DataUpdateChange(models.Model):
    _name = 'myndaris.data.update.change'
    _description = "Data Change"
    _order = 'update_id desc, sequence, id'
    _rec_name = 'label'

    update_id = fields.Many2one(
        'myndaris.data.update', string="Data Check", required=True, index=True, ondelete='cascade')
    partner_id = fields.Many2one(related='update_id.partner_id', store=True, index=True)
    company_id = fields.Many2one(related='update_id.company_id', store=True, index=True)
    user_id = fields.Many2one(related='update_id.user_id', store=True)
    answered_by = fields.Char(related='update_id.answered_by')
    date_answered = fields.Datetime(related='update_id.date_answered', store=True)
    sequence = fields.Integer()

    kind = fields.Selection(
        [
            ('field', "Contact Detail"),
            ('address', "Address"),
            ('delivery', "Delivery Address"),
            ('invoice', "Contact for Invoices"),
            ('order', "Contact for Orders"),
        ],
        string="Type", required=True)
    operation = fields.Selection(
        [('update', "Change"), ('create', "New"), ('remove', "No Longer Used")], required=True)
    field_name = fields.Char()
    target_id = fields.Many2one('res.partner', ondelete='set null')
    old_values = fields.Json()
    new_values = fields.Json()

    label = fields.Text(string="What", compute='_compute_label')
    old_text = fields.Text(string="Now in Odoo")
    new_text = fields.Text(string="Customer's Answer")
    state = fields.Selection(
        [('pending', "To Review"), ('accepted', "Accepted"), ('rejected', "Rejected")],
        string="Status", required=True, default='pending', index=True)
    decided_by_id = fields.Many2one('res.users', string="Reviewed By")
    decided_on = fields.Datetime(string="Reviewed On")
    notes = fields.Text(string="Before You Decide", compute='_compute_notes')
    needs_care = fields.Boolean(compute='_compute_notes')

    @api.depends('kind', 'operation', 'field_name')
    @api.depends_context('lang')
    def _compute_label(self):
        kinds = dict(self._fields['kind']._description_selection(self.env))
        operations = dict(self._fields['operation']._description_selection(self.env))
        fields_labels = {
            'name': _("Name"),
            'vat': _("Tax Number"),
            'email': _("Email"),
            'phone': _("Phone"),
            'mobile': _("Mobile"),
            'website': _("Website"),
            'lang': _("Language"),
        }
        for change in self:
            if change.kind == 'field':
                change.label = fields_labels.get(change.field_name, change.field_name)
            elif change.operation == 'update':
                change.label = kinds.get(change.kind)
            else:
                change.label = f"{kinds.get(change.kind)} ({operations.get(change.operation)})"

    def _get_summary(self):
        """The change in one line, for the history of the contact."""
        self.ensure_one()
        empty = _("(empty)")
        old, new = (
            ', '.join((text or '').splitlines()) or empty
            for text in (self.old_text, self.new_text))
        if self.operation == 'create':
            return Markup("<strong>%s</strong>") % new
        if self.operation == 'remove':
            return old
        return Markup("%s → <strong>%s</strong>") % (old, new)

    # === HELP FOR THE REVIEW === #

    @api.depends('state', 'target_id')
    @api.depends_context('lang')
    def _compute_notes(self):
        for change in self:
            warnings, notes = (
                change._get_notes() if change.state == 'pending' else ([], []))
            change.notes = '\n'.join(warnings + notes)
            change.needs_care = bool(warnings)

    def _get_notes(self):
        """Explain what the reviewer has to know before accepting the change.

        :return: the warnings, which leave the change out of "Accept All", and other notes
        :rtype: tuple(list, list)
        """
        self.ensure_one()
        warnings, notes = [], []
        partner, target = self.partner_id, self.target_id
        old, new = self.old_values or {}, self.new_values or {}
        if self.operation != 'create':
            if not target or not target.active:
                warnings.append(_("It has been deleted or archived after the answer."))
            elif self._is_outdated():
                warnings.append(_("It has been changed in Odoo in the meantime."))
        new_email = new.get('email')
        if new_email and new_email != email_normalize(old.get('email') or '', strict=False):
            warnings.append(_(
                "New email address. If you have any doubt, call the phone number that you already "
                "had, not a new one."))
        has_documents = partner._myndaris_has_documents()
        if 'vat' in new:
            if has_documents:
                warnings.append(_(
                    "There are documents with the old number. A different tax number is often a "
                    "different company: in that case, create a new contact."))
            if partner._myndaris_is_vat_repeated(new['vat']):
                warnings.append(_("Another contact already has this number."))
        if self.field_name == 'name' and has_documents:
            warnings.append(_(
                "There are documents with the old name. If it is another company, create a new "
                "contact."))
        if self.kind == 'address':
            if has_documents:
                warnings.append(_(
                    "There are documents with the old address. If you print them again, they can show "
                    "the new one. The old one stays written in the history of the contact."))
            if old.get('country_id') != new.get('country_id') and old.get('country_id'):
                warnings.append(_(
                    "The country changes, and with it the taxes that apply. Check the tax number "
                    "too."))
            people = len(partner.child_ids.filtered(lambda child: child.type == 'contact'))
            if people:
                notes.append(_("Shared with the people of this company: %s", people))
        if self.operation == 'remove':
            warnings.append(self._get_retire_note())
        elif self.operation == 'update' and self.kind not in ('field', 'address') and self._is_replaced():
            notes.append(self._get_retire_note())
        return warnings, notes

    def _get_retire_note(self):
        """Say what happens with the old address or person."""
        if self.kind == 'order':
            return _("The old person stays in your contacts, but not as the contact for orders.")
        if self.target_id.user_ids:
            return _("The old one has access to the customer portal, so it stays active, as another "
                     "address of this contact.")
        if self.operation == 'remove':
            return _("It will be archived, not deleted.")
        return _("The old one will be archived, so that your past documents do not change.")

    def _is_outdated(self):
        """Whether somebody has changed it in Odoo after the customer saw it."""
        old = self.old_values or {}
        return self.update_id._get_old_values(self.target_id, old) != old

    def _is_replaced(self):
        """A different name or address is a new contact: the old documents keep the old one."""
        old, new = self.old_values or {}, self.new_values or {}
        return any(new.get(name) != old.get(name) for name in ('name', *ADDRESS_FIELDS))

    def _is_automatic(self):
        """Whether the settings accept this change without review."""
        self.ensure_one()
        company = self.company_id
        return self.kind == 'field' and (
            (self.field_name in ('phone', 'mobile') and company.myndaris_accept_phone)
            or (self.field_name == 'website' and company.myndaris_accept_website)
        )

    # === DECISION === #

    def action_open_update(self):
        """Open the whole answer of the customer."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'myndaris.data.update',
            'view_mode': 'form',
            'res_id': self.update_id.id,
        }

    def action_accept(self):
        self._decide(True)
        return True

    def action_reject(self):
        self._decide(False)
        return True

    def _decide(self, accepted, automatic=False):
        """Accept or reject the changes that are still pending, with the rights of the user."""
        pending = self.filtered(lambda change: change.state == 'pending')
        for update, changes in pending.grouped('update_id').items():
            if accepted:
                changes._apply()
                update._log_changes(changes, automatic)
            # sudo: nobody can write directly who has approved a change.
            changes.sudo().write({
                'state': 'accepted' if accepted else 'rejected',
                'decided_by_id': False if automatic else self.env.uid,
                'decided_on': fields.Datetime.now(),
            })
            update._close_if_reviewed(automatic)

    def _apply(self):
        """Write the changes of one data check in the contact."""
        partner = self.partner_id
        values = {}
        for change in self:
            if change.kind in ('field', 'address'):
                values.update(change.new_values)
        address = self.filtered(lambda change: change.kind == 'address')
        invoice_contacts = partner.browse()
        if address:
            values = partner._myndaris_complete_address(values)
            # The contact for invoices needs an address of its own, which is usually a copy.
            invoice_contacts = partner.child_ids.filtered(
                lambda child: child.type == 'invoice'
                and all(child[name] == partner[name] for name in ADDRESS_FIELDS))
        if values:
            # All together, because the tax number is checked with the rules of the country.
            partner.write(values)
        if invoice_contacts:
            invoice_contacts.write({
                name: values[name] for name in partner._address_fields() if name in values})
        for change in self:
            if change.kind not in ('field', 'address'):
                change._apply_contact()

    def _apply_contact(self):
        """Create, change or archive a delivery address or a person of the customer."""
        self.ensure_one()
        target = self.target_id
        if self.operation != 'create' and not target:
            raise UserError(_(
                "\"%s\" has been deleted after the answer. Reject this change.", self.label))
        if self.operation == 'remove':
            self._retire_target()
            return
        values = target._myndaris_complete_address(self.new_values)
        if self.operation == 'create':
            target.create({**self._get_new_contact_values(), **values})
        elif not self._is_replaced():
            target.write(values)
        elif self.kind == 'order':
            # Another person, who must not inherit the job or the notes of the old one.
            target.create({**self._get_new_contact_values(), **values})
            self._retire_target()
        else:
            target.copy(values)
            self._retire_target()

    def _retire_target(self):
        """Stop using the old address or person. The person of the orders can still work there, so
        only the mark is removed."""
        if self.kind == 'order':
            self.target_id.myndaris_order_contact = False
        else:
            self.target_id._myndaris_retire()

    def _get_new_contact_values(self):
        partner = self.partner_id
        values = {
            'parent_id': partner.id,
            'company_id': partner.company_id.id,
            'lang': partner.lang,
            'user_id': partner.user_id.id,
            'type': 'contact' if self.kind == 'order' else self.kind,
        }
        if self.kind == 'invoice':
            # Odoo prints the address of this contact on the invoices.
            values.update(partner._convert_to_write(
                {name: partner[name] for name in partner._address_fields()}))
        elif self.kind == 'order':
            values.update(myndaris_order_contact=True, function=_("Orders"))
        return values
