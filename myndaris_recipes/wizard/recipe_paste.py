import re

from odoo import _, fields, models
from odoo.exceptions import UserError

SIGNS = {'⅛': 1 / 8, '¼': 1 / 4, '⅓': 1 / 3, '½': 1 / 2, '⅔': 2 / 3, '¾': 3 / 4}
QUANTITY_RE = re.compile(rf'''
    (?:(?P<whole>\d+)\s+(?:(?:and|y)\s+)?)?(?P<top>\d+)\s*[/⁄]\s*(?P<bottom>[1-9]\d*)    # 1 1/2, 1 and 1/2, 3/4
    | (?:(?P<sign_whole>\d+)\s*(?:(?:and|y)\s+)?)?(?P<sign>[{''.join(SIGNS)}])           # 1½, 1 and ½, ½
    | (?P<number>\d+(?:[.,]\d+)?)                                                       # 200, 0.5, 0,5
''', re.VERBOSE | re.IGNORECASE)
# What comes after a number that is not a quantity: "2-3", "1 to 2", "70%"
NOT_QUANTITY_RE = re.compile(rf"\s*(?:[-–—]|%|/|[.,]?\d)|\s+(?:to|or|and|a|o|ó|u|y)\s+[\d{''.join(SIGNS)}]", re.IGNORECASE)
THOUSANDS_RE = re.compile(r'[1-9]\d{0,2}[.,]\d{3}')
# Units so small that "1,250" is more than a thousand. With the others, such as kilos, it is one and a quarter.
SMALL_UNITS = ('myndaris_recipes.recipe_unit_g', 'myndaris_recipes.recipe_unit_ml')
BULLET_RE = re.compile(r'^\s*[-–—•*·▢☐□]+\s*')
STEP_NUMBER_RE = re.compile(r'^\s*(?:\d{1,2}\s*[.):ºª-]+)\s+')
# "200 g of flour", "200 g de harina"
LINK_WORD_RE = re.compile(r'^(?:of|de|di)\s+', re.IGNORECASE)


class RecipePaste(models.TransientModel):
    _name = 'myndaris.recipe.paste'
    _description = "Paste a Recipe"

    recipe_id = fields.Many2one('myndaris.recipe', required=True, ondelete='cascade')
    ingredients = fields.Text()
    steps = fields.Text()
    replace = fields.Boolean(string="Replace what the recipe has now")

    def _parse_amount(self, text, units):
        """ Return the quantity, the unit and the name of the ingredient, or 0, no unit and the same text.
        Ranges such as "2-3" or "1 to 2" are not a quantity: they stay in the text. """
        unit = self.env['myndaris.recipe.unit']
        match = QUANTITY_RE.match(text)
        if not match or NOT_QUANTITY_RE.match(text, match.end()):
            return 0, unit, text
        link = unit._get_link_word()
        words = text[match.end():].split()
        name = ' '.join(words)
        for size in (2, 1):  # "cucharadas soperas" before "cucharadas"
            found, rest = units.get(' '.join(words[:size]).rstrip('.').lower()), ' '.join(words[size:])
            if not found or not rest:
                continue
            if found.use_fractions and f' {link} ' in rest and not rest.startswith((f'{link} ', '(')):
                break  # "cucharadas colmadas de azúcar" would not read well if it were divided.
            unit, name = found, LINK_WORD_RE.sub('', rest)
            break
        if not name:
            return 0, unit, text
        if match['top']:
            quantity = int(match['whole'] or 0) + int(match['top']) / int(match['bottom'])
        elif match['sign']:
            quantity = int(match['sign_whole'] or 0) + SIGNS[match['sign']]
        elif THOUSANDS_RE.fullmatch(match['number']) and (
                not unit or unit.get_external_id()[unit.id] in SMALL_UNITS):
            quantity = int(re.sub(r'[.,]', '', match['number']))
        else:
            quantity = float(match['number'].replace(',', '.'))
        return quantity, unit, name

    def _parse_ingredients(self):
        """ Return the values of a line for each line of the text. """
        units = self.env['myndaris.recipe.unit']._get_unit_by_text()
        lines = []
        for text in (self.ingredients or '').splitlines():
            text = BULLET_RE.sub('', text).strip()
            if not text:
                continue
            if text.endswith(':'):
                lines.append({'display_type': 'section', 'name': text[:-1].strip() or text})
                continue
            quantity, unit, name = self._parse_amount(text, units)
            name, _comma, note = name.partition(', ')
            lines.append({'quantity': quantity, 'unit_id': unit.id, 'name': name or text, 'note': note.strip()})
        return lines

    def _parse_steps(self):
        """ Return the values of a step for each paragraph, or for each line if there are no empty lines. """
        text = (self.steps or '').strip()
        parts = re.split(r'\n\s*\n', text) if re.search(r'\n\s*\n', text) else text.splitlines()
        parts = [STEP_NUMBER_RE.sub('', BULLET_RE.sub('', part)).strip() for part in parts]
        return [{'description': part} for part in parts if part]

    def action_paste(self):
        self.ensure_one()
        recipe = self.recipe_id
        ingredients, steps = self._parse_ingredients(), self._parse_steps()
        if not ingredients and not steps:
            raise UserError(_("Paste the ingredients, the steps or both."))
        values = {}
        for field_name, lines in (('ingredient_ids', ingredients), ('step_ids', steps)):
            if lines:
                current = recipe[field_name]
                first = 1 if self.replace else max(current.mapped('sequence'), default=0) + 1
                values[field_name] = [(5,)] if self.replace else []
                values[field_name] += [(0, 0, {**line, 'sequence': first + i}) for i, line in enumerate(lines)]
        recipe.write(values)
        return {'type': 'ir.actions.act_window_close'}
