import re
from urllib.parse import urlsplit

from stdnum.util import get_cc_module

from odoo import models
from odoo.exceptions import ValidationError
from odoo.tools import email_normalize

ADDRESS_FIELDS = ('street', 'street2', 'zip', 'city', 'state_id', 'country_id')
PERSON_FIELDS = ('name', 'email', 'phone', 'mobile')
SIZES = {
    'name': 128, 'vat': 32, 'email': 254, 'phone': 40, 'mobile': 40, 'website': 200, 'lang': 20,
    'street': 128, 'street2': 128, 'zip': 24, 'city': 64, 'state_id': 9, 'country_id': 9,
}
COMMENT_SIZE = 1000
MAX_DELIVERIES = 20
NEW_DELIVERIES = ('new1', 'new2', 'new3')

# A number with its usual separators and, perhaps, an extension.
PHONE_RE = re.compile(r'([+\d\s().\-/]{5,}?)(\s?(ext\.?|x|#)\s?\d{1,6})?', re.IGNORECASE)
HOST_RE = re.compile(r'([^\W_]([\w-]{0,61}[^\W_])?\.)+[^\W\d_]{2,}')


class DataUpdate(models.Model):
    """What the private page shows and how its answer is read."""
    _inherit = 'myndaris.data.update'

    # === WHAT THE PAGE SHOWS === #

    def _get_mode(self, name):
        return self.company_id.sudo()[f'myndaris_ask_{name}']

    def _get_page(self):
        """Return the blocks of the page, only with what the company has chosen to show.

        :rtype: dict
        """
        self.ensure_one()
        _ = self.env._
        partner = self.partner_id
        page = {'fields': [], 'address': None, 'deliveries': None, 'contacts': []}
        for name, label in self._get_simple_fields().items():
            mode = self._get_mode('phone' if name == 'mobile' else name)
            if mode != 'hide':
                page['fields'].append({
                    'name': name, 'label': label, 'mode': mode,
                    'text': self._get_field_text(name, partner[name]),
                    'inputs': [{
                        **self._get_input('', name, own=True), 'name': name, 'label': label}],
                })
        if self._get_mode('address') != 'hide':
            page['address'] = {
                'prefix': 'address', 'mode': self._get_mode('address'),
                'text': self._get_address_text(partner),
                'inputs': [self._get_input('address', name, own=True) for name in ADDRESS_FIELDS],
            }
        if self._get_mode('delivery') != 'hide':
            page['deliveries'] = {
                'mode': self._get_mode('delivery'),
                'addresses': [{
                    'prefix': f'delivery{address.id}', 'partner': address,
                    'name': address.name,
                    'text': self._get_person_text(address, PERSON_FIELDS + ADDRESS_FIELDS),
                    'inputs': self._get_delivery_inputs(f'delivery{address.id}'),
                } for address in self._get_deliveries()],
                'new': [{
                    'prefix': prefix, 'inputs': self._get_delivery_inputs(prefix),
                } for prefix in NEW_DELIVERIES],
            }
        roles = {
            'invoice': (_("Invoices"), _("The person who receives our invoices.")),
            'order': (_("Orders"), _("The person in your company who takes care of the orders.")),
        }
        for role, (label, help_text) in roles.items():
            if self._get_mode(role) != 'hide':
                contact = self._get_role_contact(role)
                page['contacts'].append({
                    'prefix': role, 'label': label, 'help': help_text, 'partner': contact,
                    'mode': self._get_mode(role),
                    'text': self._get_person_text(contact, PERSON_FIELDS),
                    'inputs': [self._get_input(role, name) for name in PERSON_FIELDS],
                })
        page['can_correct'] = any(
            block and block['mode'] == 'ask'
            for block in (*page['fields'], page['address'], page['deliveries'], *page['contacts']))
        return page

    def _get_simple_fields(self):
        """Names and labels of the details that are only one value."""
        _ = self.env._
        labels = {
            'name': _("Name"),
            'vat': self.partner_id.country_id.vat_label or _("Tax number"),
            'email': _("Email"),
            'phone': _("Phone"),
            'mobile': _("Mobile"),
            'website': _("Website"),
        }
        if len(self.env['res.lang'].get_installed()) > 1:
            labels['lang'] = _("Language we write to you in")
        return labels

    def _get_contacts_domain(self):
        """The people and addresses of the customer, without those of other companies of this Odoo."""
        return [
            ('commercial_partner_id', '=', self.partner_id.id),
            ('id', '!=', self.partner_id.id),
            ('company_id', 'in', (False, self.company_id.id)),
        ]

    def _get_deliveries(self):
        return self.env['res.partner'].search(
            [*self._get_contacts_domain(), ('type', '=', 'delivery')],
            order='id', limit=MAX_DELIVERIES)

    def _get_role_contact(self, role):
        """Return the person of the company who receives those documents, if there is one."""
        if role == 'invoice':
            used = self.partner_id.address_get(['invoice'])['invoice']
            domain = [('type', '=', 'invoice'), ('id', '=', used)]
        else:
            domain = [('myndaris_order_contact', '=', True)]
        return self.env['res.partner'].search([*self._get_contacts_domain(), *domain], limit=1)

    def _get_input(self, prefix, name, own=False):
        """Describe an input of the form.

        :param str prefix: block of the input
        :param str name: field of the contact
        :param bool own: whether it is about the customer, so that the browser can fill it in. It
            must not do it with the other people and addresses.
        """
        _ = self.env._
        label, kind, autocomplete, width = {
            'name': (_("Name"), 'text', 'organization', 12),
            'vat': (_("Tax number"), 'text', 'off', 6),
            'email': (_("Email"), 'email', 'email', 6),
            'phone': (_("Phone"), 'tel', 'tel', 6),
            'mobile': (_("Mobile"), 'tel', 'tel', 6),
            'website': (_("Website"), 'text', 'url', 6),
            'lang': (_("Language"), 'lang', 'off', 6),
            'street': (_("Street and number"), 'text', 'address-line1', 12),
            'street2': (_("Floor, unit, building (optional)"), 'text', 'address-line2', 12),
            'zip': (_("Postcode"), 'text', 'postal-code', 4),
            'city': (_("City"), 'text', 'address-level2', 8),
            'state_id': (_("State or province"), 'state', 'address-level1', 6),
            'country_id': (_("Country"), 'country', 'country', 6),
        }[name]
        return {
            'name': f'{prefix}_{name}', 'label': label, 'kind': kind, 'size': SIZES[name],
            'autocomplete': autocomplete if own else 'off', 'class': f'col-sm-{width}',
        }

    def _get_delivery_inputs(self, prefix):
        names = ('name', *ADDRESS_FIELDS, 'email', 'phone', 'mobile')
        inputs = [self._get_input(prefix, name) for name in names]
        inputs[0]['label'] = self.env._("Name of the place or person")
        return inputs

    # === TEXTS === #

    def _get_field_text(self, name, value):
        if name == 'lang':
            return dict(self.env['res.lang'].get_installed()).get(value, '').split('/')[-1].strip()
        return value or ''

    def _get_address_text(self, values):
        """Return the address in several lines, in the order of its country.

        :param values: contact or dictionary with the fields of the address
        """
        if not isinstance(values, dict):
            values = {name: values[name] for name in ADDRESS_FIELDS}
        text = self.env['res.partner'].new(values)._display_address(without_company=True)
        return '\n'.join(filter(None, (line.strip() for line in text.splitlines())))

    def _get_person_text(self, values, names):
        """Return the name of a person or place and, of the fields in `names`, the address, the
        email and the phone."""
        lines = [values['name']]
        if any(name in ADDRESS_FIELDS for name in names):
            lines.append(self._get_address_text({name: values[name] for name in ADDRESS_FIELDS}))
        lines += [values[name] for name in ('email', 'phone', 'mobile') if name in names]
        return '\n'.join(filter(None, lines))

    # === VALUES OF THE FORM === #

    def _get_form_values(self):
        """Return what the fields of the form contain at first, by the name of each input."""
        self.ensure_one()
        page = self._get_page()
        values = self._get_block_values(
            '', self.partner_id, [row['name'] for row in page['fields']])
        if page['address']:
            values.update(self._get_block_values('address', self.partner_id, ADDRESS_FIELDS))
        if page['deliveries']:
            for block in page['deliveries']['addresses']:
                values.update(self._get_block_values(
                    block['prefix'], block['partner'], PERSON_FIELDS + ADDRESS_FIELDS))
            for block in page['deliveries']['new']:
                values[f"{block['prefix']}_country_id"] = str(self.partner_id.country_id.id or '')
        for block in page['contacts']:
            values.update(self._get_block_values(block['prefix'], block['partner'], PERSON_FIELDS))
        return values

    def _get_block_values(self, prefix, partner, names):
        values = {}
        for name in names:
            value = partner[name]
            if name.endswith('_id'):
                value = str(value.id or '')
            elif name == 'lang' and value not in dict(self.env['res.lang'].get_installed()):
                value = ''  # the form cannot offer it
            values[self._get_key(prefix, name)] = value or ''
        return values

    def _get_key(self, prefix, name):
        """Name of the input."""
        return f'{prefix}_{name}' if prefix else name

    # === READING THE ANSWER === #

    def _read_answer(self, post, seen=None):
        """Check what the customer has sent and find the differences with what the form showed.

        Only the fields that the company asks for are read. Anything else is ignored.

        :param dict post: values of the form
        :param dict seen: values that the form had at first, as returned by `_get_form_values`. The
            contact can be different now.
        :return: the changes, the error messages by input and the clean values of the form
        :rtype: tuple(list, dict, dict)
        """
        self.ensure_one()
        staff = self.with_context(lang=self._get_staff_lang())
        partner = self.partner_id
        page = self._get_page()
        seen = seen or self._get_form_values()
        changes, errors, values = [], {}, {}

        address_change = None
        country = partner.country_id
        if page['address'] and page['address']['mode'] == 'ask':
            old, new = self._compare('address', partner, ADDRESS_FIELDS, post, seen, values)
            if new != old:
                self._check_address('address', new, errors)
                country = country.browse(new['country_id'] or [])
                address_change = {
                    'kind': 'address', 'operation': 'update', 'target_id': partner.id,
                    'old_values': old, 'new_values': new,
                    'old_text': staff._get_address_text(partner),
                    'new_text': staff._get_address_text(new),
                }

        for row in page['fields']:
            name = row['name']
            if row['mode'] != 'ask' or name not in post:
                continue
            old, new = (
                block[name] for block in self._compare('', partner, (name,), post, seen, values))
            if new == old:
                continue
            new, error = self._check_field(name, new, country)
            if error:
                errors[name] = error
            elif new != old:
                changes.append({
                    'kind': 'field', 'operation': 'update', 'field_name': name,
                    'target_id': partner.id,
                    'old_values': {name: old}, 'new_values': {name: new},
                    'old_text': staff._get_field_text(name, partner[name]),
                    'new_text': staff._get_field_text(name, new),
                })
        if address_change:
            changes.append(address_change)

        if page['deliveries'] and page['deliveries']['mode'] == 'ask':
            blocks = [(block['prefix'], block['partner'])
                      for block in page['deliveries']['addresses']]
            blocks += [(prefix, partner.browse()) for prefix in NEW_DELIVERIES]
            for prefix, address in blocks:
                changes += self._read_contact(
                    'delivery', prefix, address, PERSON_FIELDS + ADDRESS_FIELDS, post, seen, values,
                    errors)
        for block in page['contacts']:
            if block['mode'] == 'ask':
                changes += self._read_contact(
                    block['prefix'], block['prefix'], block['partner'], PERSON_FIELDS, post,
                    seen, values, errors)
        return changes, errors, values

    def _compare(self, prefix, partner, names, post, seen, values):
        """Find what the customer has changed in some inputs.

        What the customer leaves as it was takes the value that the contact has now. It can be
        another one, if somebody has corrected it in Odoo while the form was open. The fields of an
        address go together, because mixing two addresses makes no sense.

        :return: the old values, which are those that the customer saw, and the new ones
        :rtype: tuple(dict, dict)
        """
        new = self._read_block(prefix, names, post, values)
        shown = self._read_block(prefix, names, seen, {})
        now = self._get_old_values(partner, names)
        if not partner:
            return now, (now if new == shown else new)
        form = self._get_block_values(prefix, partner, names)
        old = {}
        address = [name for name in names if name in ADDRESS_FIELDS]
        for group in (address, *([name] for name in names if name not in ADDRESS_FIELDS)):
            is_same = all(
                form[self._get_key(prefix, name)] == seen.get(self._get_key(prefix, name), '')
                for name in group)
            is_touched = any(new[name] != shown[name] for name in group)
            for name in group:
                if is_same or not is_touched:
                    old[name] = now[name]
                    if new[name] == shown[name]:
                        new[name] = now[name]
                else:
                    old[name] = shown[name]
        return old, new

    def _read_block(self, prefix, names, post, values):
        """Clean some inputs, add them to `values` and return them ready for the contact."""
        block = {}
        for name in names:
            key = self._get_key(prefix, name)
            value = post.get(key)
            value = value if isinstance(value, str) else ''
            value = ''.join(char if char.isprintable() else ' ' for char in value)
            value = ' '.join(value.split())[:SIZES[name]].strip()
            values[key] = value
            block[name] = value or False
        if 'country_id' in names:
            # sudo: the visitor can choose any country; the identifiers come from the browser.
            country = self._get_sent_record('res.country', block['country_id'])
            state = self._get_sent_record('res.country.state', block['state_id'])
            block['country_id'] = country.id
            block['state_id'] = state.id if state.country_id == country else False
        return block

    def _get_sent_record(self, model, value):
        records = self.env[model].sudo()
        if not value or not value.isdecimal() or not value.isascii():
            return records
        return records.browse(int(value)).exists()

    def _get_old_values(self, partner, names):
        return {
            name: partner[name].id if name.endswith('_id')
            else ' '.join((partner[name] or '').split()) or False
            for name in names
        }

    def _read_contact(self, kind, prefix, partner, names, post, seen, values, errors):
        """Read one person or delivery address: it can be new, different or not used any more.

        :return: a list with its change, or an empty one
        """
        if f'{prefix}_name' not in post:
            return []
        staff = self.with_context(lang=self._get_staff_lang())
        with_address = 'street' in names
        old, new = self._compare(prefix, partner, names, post, seen, values)
        change = {
            'kind': kind, 'operation': 'update' if partner else 'create', 'target_id': partner.id,
            'old_values': old, 'new_values': new,
            'old_text': staff._get_person_text(partner, names) if partner else False,
            'new_text': False,
        }
        # The form already has the country of the new addresses, although nobody writes them.
        is_empty, was_empty = (
            not any(
                block.get(self._get_key(prefix, name)) for name in names if name != 'country_id')
            for block in (values, seen))
        # Some addresses have nothing to show here, such as those for the invoices with only a street:
        # an empty block is only an answer if it was not empty before.
        if partner and (post.get(f'{prefix}_remove') or (is_empty and not was_empty)):
            values[f'{prefix}_remove'] = '1'
            if kind == 'invoice':  # its address goes away too, although the page does not show it
                change['old_text'] = staff._get_person_text(partner, names + ADDRESS_FIELDS)
            return [{**change, 'operation': 'remove', 'new_values': {}}]
        if new == old or (not partner and is_empty):
            return []
        _ = self.env._
        if not new['name'] and (not partner or old['name']):
            errors[f'{prefix}_name'] = _("Please write the name.")
        for name in ('email', 'phone', 'mobile'):
            if new[name] and new[name] != old[name]:
                new[name], error = self._check_field(name, new[name], None)
                if error:
                    errors[f'{prefix}_{name}'] = error
        if with_address:
            if any(new[name] != old[name] for name in ADDRESS_FIELDS):
                self._check_address(prefix, new, errors)
        elif not new['email'] and not new['phone'] and not new['mobile']:
            errors[f'{prefix}_email'] = _("Please write an email address or a phone number.")
        if new == old:
            return []
        if partner:
            # Only what is different, so that the reviewer sees it at a glance.
            names = [name for name in names if new[name] != old[name]]
            change['old_text'] = staff._get_person_text(partner, names)
        change['new_text'] = staff._get_person_text(new, names)
        return [change]

    def _check_address(self, prefix, address, errors):
        _ = self.env._
        messages = {
            'street': _("Please write the street and the number."),
            'city': _("Please write the city."),
            'country_id': _("Please choose the country."),
        }
        for name, message in messages.items():
            if not address[name]:
                errors[f'{prefix}_{name}'] = message

    def _check_field(self, name, value, country):
        """Check a new value.

        :return: the value as it has to be stored and the error message, if there is one
        """
        _ = self.env._
        if name == 'name' and not value:
            return value, _("Please write the name.")
        if name == 'email':
            email = email_normalize(value or '')
            return email, None if email else _("Please write one valid email address.")
        if name == 'lang' and value not in dict(self.env['res.lang'].get_installed()):
            return value, _("Please choose a language.")
        if not value:
            return value, None
        if name in ('phone', 'mobile') and not self._is_phone_number(value):
            return value, _("Please write only one phone number, without other texts.")
        if name == 'website':
            website = self._clean_website_address(value)
            return website or value, None if website else _(
                "Please write the address of the website, such as www.example.com.")
        if name == 'vat':
            vat = self._clean_vat(value, country)
            return vat or value, None if vat else _(
                "This number does not look right for %s. Please check it. If you are sure, leave the "
                "old one and write it in the comments.", country.name)
        return value, None

    def _is_phone_number(self, value):
        """Whether it looks like one phone number of any country (15 digits at most)."""
        match = PHONE_RE.fullmatch(value)
        return bool(match) and value.count('+') <= 1 and (
            5 <= sum(char.isdigit() for char in match[1]) <= 15)

    def _clean_website_address(self, value):
        """Return the website with its protocol, or False if it is not a web address."""
        if '://' not in value:
            value = f'https://{value}'
        try:
            parts = urlsplit(value)
            host = parts.hostname or ''
        except ValueError:
            return False
        if parts.scheme not in ('http', 'https') or parts.username or ' ' in value:
            return False
        return value if HOST_RE.fullmatch(host) else False

    def _clean_vat(self, vat, country):
        """Check the tax number with the rules of its country, without calling any service.

        :return: the number as Odoo stores it, or False if it is not valid
        """
        if not country or vat in ('/', 'NA', 'na'):
            return vat
        Partner = self.env['res.partner']
        if hasattr(Partner, '_fix_vat_number'):  # with the Invoicing app
            vat = Partner._fix_vat_number(vat, country.id)
            try:
                Partner.new({'vat': vat, 'country_id': country.id, 'is_company': True}).check_vat()
            except ValidationError:
                return False
            return vat
        rules = get_cc_module(country.code, 'vat')
        return vat if not rules or rules.is_valid(vat) else False
