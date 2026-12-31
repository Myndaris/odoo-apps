from odoo.fields import Command


class CalculatorMixin:
    """ A small calculator: area x price, with an extra that depends on a checkbox. """

    # As the user of the tests, without the limits of a normal employee.
    _test_user_groups = None

    @classmethod
    def _create_calculator(cls, **values):
        return cls.env['myndaris.calculator'].create({
            'name': "Floor",
            'intro': "Price of a <b>new</b> floor",
            'note': "Taxes not included",
            'currency_id': cls.env.ref('base.EUR').id,
            'user_id': False,
            'field_ids': [
                Command.create({
                    'sequence': 1, 'label': "Area", 'code': 'area', 'field_type': 'slider', 'unit': "m²",
                    'default_value': 20, 'min_value': 5, 'max_value': 100, 'step': 0.5}),
                Command.create({
                    'sequence': 2, 'label': "Floor", 'code': 'price', 'field_type': 'buttons', 'choice_ids': [
                        Command.create({'sequence': 1, 'label': "Vinyl", 'value': 25}),
                        Command.create({'sequence': 2, 'label': "Oak", 'value': 60.5, 'is_default': True}),
                    ]}),
                Command.create({
                    'sequence': 3, 'label': "Remove the old floor", 'code': 'remove', 'field_type': 'checkbox',
                    'checked_value': 8}),
                Command.create({
                    'sequence': 4, 'label': "Floor number", 'code': 'level', 'field_type': 'number',
                    'default_value': 0, 'min_value': 0, 'max_value': 0, 'visible_if': 'remove > 0'}),
            ],
            'result_ids': [
                Command.create({
                    'sequence': 1, 'label': "Secret margin", 'code': 'margin', 'formula': '1.1', 'display': 'hidden'}),
                Command.create({
                    'sequence': 2, 'label': "Total", 'code': 'total', 'result_type': 'currency', 'display': 'main',
                    'formula': 'area * (price + remove) * margin + level * 10'}),
                Command.create({
                    'sequence': 3, 'label': "Boxes", 'code': 'boxes', 'formula': 'ceil(area / 2.2)', 'decimals': 0}),
            ],
            **values,
        })

    @classmethod
    def _get_choice(cls, calculator, label):
        return str(calculator.field_ids.choice_ids.filtered(lambda choice: choice.label == label).id)
