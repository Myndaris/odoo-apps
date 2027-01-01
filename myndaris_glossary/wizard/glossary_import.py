import base64
import csv
import io
import re

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools import html_sanitize, plaintext2html

from ..text_tools import normalize, split_list

MAX_SIZE = 5 * 1024 * 1024
MAX_ROWS = 5000
MAX_NOTES = 30
# What people may write in the first row, without accents
COLUMNS = {
    'name': ('term', 'word', 'name', 'termino', 'palabra', 'nombre'),
    'definition': ('definition', 'short definition', 'description', 'meaning',
                   'definicion', 'definicion corta', 'descripcion', 'significado'),
    'synonyms': ('synonyms', 'synonym', 'also called', 'sinonimos', 'sinonimo', 'tambien llamado'),
    'text': ('text', 'full text', 'content', 'explanation', 'texto', 'texto completo', 'contenido', 'explicacion'),
    'categories': ('categories', 'category', 'categorias', 'categoria'),
    'related': ('related', 'related terms', 'see also', 'relacionados', 'terminos relacionados', 'ver tambien'),
    'original': ('original', 'original term', 'termino original'),
}
HTML_RE = re.compile(r'</?[a-zA-Z][^<>]*>')


class GlossaryImport(models.TransientModel):
    _name = 'myndaris.glossary.import'
    _description = "Import Glossary Terms"

    file = fields.Binary(string="CSV File", attachment=False)
    filename = fields.Char()
    lang_id = fields.Many2one(
        'res.lang', string="Language of the File", default=lambda self: self.env['res.lang']._lang_get(self.env.lang or 'en_US').id,
        domain="[('active', '=', True)]")
    has_languages = fields.Boolean(default=lambda self: len(self.env['res.lang'].get_installed()) > 1)
    website_id = fields.Many2one('website', string="Website", help="Leave it empty to show the terms in all your websites.")
    update_existing = fields.Boolean(
        string="Update the terms that already exist", default=True, help="Without it, they stay as they are.")
    publish = fields.Boolean(string="Publish the new terms")
    created_count = fields.Integer(readonly=True)
    updated_count = fields.Integer(readonly=True)
    notes = fields.Text(readonly=True)
    is_done = fields.Boolean(readonly=True)

    def action_import(self):
        self.ensure_one()
        rows = self._read_rows()
        created, updated, notes = self._import_rows(rows)
        if len(notes) > MAX_NOTES:
            notes = notes[:MAX_NOTES] + [_("Other rows with a notice: %s", len(notes) - MAX_NOTES)]
        self.write({
            'file': False,
            'is_done': True,
            'created_count': len(created),
            'updated_count': len(updated),
            'notes': '\n'.join(notes),
        })
        return {
            'type': 'ir.actions.act_window',
            'name': _("Import from CSV"),
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }

    # === READ THE FILE === #

    def _get_content(self):
        return base64.b64decode(self.file or b'')

    def _read_rows(self):
        """ Return the rows of the file as dictionaries, with the keys of COLUMNS and the number of the row. """
        content = self._get_content()
        if not content:
            raise UserError(_("Choose a CSV file."))
        if len(content) > MAX_SIZE:
            raise UserError(_("The file is too big. The maximum is 5 MB: divide it into several files."))
        if content.startswith((b'PK\x03\x04', b'\xd0\xcf\x11\xe0')):
            raise UserError(_("This is a spreadsheet. Open it and save it as CSV, then import that file."))
        text = self._decode(content)
        try:
            lines = list(csv.reader(io.StringIO(text, newline=''), delimiter=self._get_delimiter(text)))
        except csv.Error as error:
            raise UserError(_("The file cannot be read: %s", error)) from error
        keys = self._get_keys(lines[0]) if lines else {}
        if 'name' not in keys.values() or 'definition' not in keys.values():
            raise UserError(_(
                "The first row must have the names of the columns, at least \"term\" and \"definition\". "
                "Download the example file to see how to write it."))
        if len(lines) - 1 > MAX_ROWS:
            raise UserError(_("The file has more than %s rows. Divide it into several files.", MAX_ROWS))
        return [
            {'number': number, **{key: line[column].strip() for column, key in keys.items() if column < len(line)}}
            for number, line in enumerate(lines[1:], start=2) if any(cell.strip() for cell in line)
        ]

    def _decode(self, content):
        """ Spreadsheets save CSV files in UTF-8, in UTF-16 or, in old versions, in Windows-1252. """
        encodings = ['utf-16'] if content.startswith((b'\xff\xfe', b'\xfe\xff')) else ['utf-8-sig', 'cp1252']
        for encoding in encodings:
            try:
                return content.decode(encoding)
            except UnicodeDecodeError:
                continue
        raise UserError(_("The file cannot be read. Save it again as CSV with the UTF-8 encoding."))

    def _get_delimiter(self, text):
        header = text.split('\n', 1)[0]
        return max((',', ';', '\t'), key=header.count)

    def _get_keys(self, header):
        """ Return the key of each column that is known, by its position. """
        names = {name: key for key, names in COLUMNS.items() for name in names}
        keys = {}
        for position, title in enumerate(header):
            key = names.get(normalize(title.replace('_', ' ')))
            if key and key not in keys.values():
                keys[position] = key
        return keys

    # === SAVE THE TERMS === #

    def _import_rows(self, rows):
        """ Create or update a term for each row. Return the new terms, the updated ones and the notices. """
        Term = self.env['myndaris.glossary.term'].with_context(lang=self.lang_id.code or self.env.lang)
        created, updated, notes = Term.browse(), Term.browse(), []
        existing = self._get_terms_by_name(Term)
        originals = {}
        if any(row.get('original') for row in rows):
            originals = self._get_terms_by_name(Term.with_context(lang=self._get_main_lang()))
        categories = {normalize(item.name): item for item in self.env['myndaris.glossary.category'].with_env(Term.env).search([])}
        related = []
        for row in rows:
            name = row.get('name')
            if not name or not row.get('definition'):
                notes.append(_("Row %s: without a term or without a definition, it was not imported.", row['number']))
                continue
            original = row.get('original')
            term = (originals if original else existing).get(normalize(original or name), Term.browse())
            if original and not term:
                notes.append(_("Row %(number)s: there is no term called \"%(name)s\" to translate.",
                               number=row['number'], name=original))
                continue
            if term and self.website_id and not term.website_id:
                notes.append(_("Row %(number)s: \"%(name)s\" is shared by all the websites and was not changed.",
                               number=row['number'], name=term.name))
                continue
            values = {'name': name, 'definition': row['definition']}
            if row.get('synonyms'):
                values['synonyms'] = ', '.join(split_list(row['synonyms']))
            if original:
                if values.get('synonyms') and not term.synonyms:
                    term.synonyms = ''  # Without a value, Odoo would use the translation in the main language too.
                term.with_env(Term.env).write(values)
                updated |= term
                continue
            if term and not self.update_existing:
                notes.append(_("Row %(number)s: \"%(name)s\" already exists.", number=row['number'], name=name))
                continue
            if row.get('text'):
                text = row['text']
                values['description'] = html_sanitize(text) if HTML_RE.search(text) else plaintext2html(text)
            if row.get('categories'):
                values['category_ids'] = [(6, 0, [
                    self._get_category(categories, category, Term.env).id for category in split_list(row['categories'])])]
            if term:
                term.write(values)
                updated |= term
            else:
                term = Term.create({**values, 'website_id': self.website_id.id})
                existing[normalize(name)] = term
                created |= term
            if row.get('related'):
                related.append((row['number'], term, split_list(row['related'])))

        # At the end, because a term can name others that come later in the file
        for number, term, names in related:
            found = Term.browse()
            for name in names:
                other = existing.get(normalize(name))
                if other:
                    found |= other
                else:
                    notes.append(_("Row %(number)s: the related term \"%(name)s\" does not exist.", number=number, name=name))
            term.related_ids |= found - term
        if self.publish:
            created.write({'is_published': True})
        return created, updated - created, notes

    def _get_terms_by_name(self, Term):
        """ Return the terms of the chosen website by their name. Those of the website go before those of all of them. """
        terms = Term.search([('website_id', 'in', (False, self.website_id.id))])
        return {normalize(term.name): term for term in terms.sorted(lambda term: bool(term.website_id))}

    def _get_main_lang(self):
        website = self.website_id or self.env['website'].search([], limit=1)
        return website.default_lang_id.code

    def _get_category(self, categories, name, env):
        key = normalize(name)
        if key not in categories:
            categories[key] = env['myndaris.glossary.category'].create({'name': name})
        return categories[key]
