from odoo.tests import BaseCase, tagged

from ..tools.formula import FormulaError, evaluate, get_names, parse, round_half_up


@tagged('post_install', '-at_install')
class TestFormula(BaseCase):

    def _calculate(self, formula, **values):
        return evaluate(parse(formula), values)

    def _get_error(self, formula, **values):
        with self.assertRaises(FormulaError) as error:
            self._calculate(formula, **values)
        return error.exception.code, error.exception.text

    def test_operations_and_priorities(self):
        for formula, expected in (
            ('1 + 2 * 3', 7),
            ('(1 + 2) * 3', 9),
            ('10 - 4 - 3', 3),
            ('24 / 4 / 2', 3),
            ('2 ^ 3 ^ 2', 512),
            ('-2 ^ 2', -4),
            ('2 ^ -1', 0.5),
            ('-(-3)', 3),
            ('2 * -3', -6),
            ('.5 + 1.25', 1.75),
            ('Area * 2', 8),
        ):
            with self.subTest(formula=formula):
                self.assertAlmostEqual(self._calculate(formula, area=4.0), expected)

    def test_functions(self):
        for formula, expected in (
            ('min(3, 1, 2)', 1),
            ('max(5)', 5),
            ('round(2.5)', 3),
            ('round(-2.5)', -3),
            ('round(1.005, 2)', 1.01),
            ('round(1234, -2)', 1200),
            ('ceil(2.1)', 3),
            ('floor(2.9)', 2),
            ('abs(-4)', 4),
            ('if(3 > 2, 10, 20)', 10),
            ('if(3 < 2; 10; 20)', 20),
            ('and(1, 2 > 1)', 1),
            ('or(0, 0)', 0),
            ('not(0)', 1),
        ):
            with self.subTest(formula=formula):
                self.assertAlmostEqual(self._calculate(formula), expected)

    def test_comparisons(self):
        for formula, expected in (
            ('2 < 3', 1), ('2 <= 2', 1), ('2 > 3', 0), ('3 >= 4', 0),
            ('2 = 2', 1), ('2 == 3', 0), ('2 <> 3', 1), ('2 != 2', 0),
        ):
            with self.subTest(formula=formula):
                self.assertEqual(self._calculate(formula), expected)

    def test_decimals_are_not_exact_in_a_computer(self):
        self.assertEqual(self._calculate('ceil(0.1 * 3 * 10)'), 3)
        self.assertEqual(self._calculate('floor(0.29 * 100)'), 29)
        self.assertEqual(self._calculate('0.1 + 0.2 = 0.3'), 1)
        self.assertEqual(self._calculate('0.1 + 0.2 > 0.3'), 0)
        self.assertEqual(round_half_up(8.345, 2), 8.35)

    def test_only_the_needed_part_is_calculated(self):
        self.assertEqual(self._calculate('if(b = 0, 0, a / b)', a=1.0, b=0.0), 0)
        self.assertEqual(self._calculate('and(b > 0, a / b > 2)', a=1.0, b=0.0), 0)
        self.assertEqual(self._calculate('or(b = 0, a / b > 2)', a=1.0, b=0.0), 1)

    def test_errors_of_the_text(self):
        for formula, expected in (
            ('', ('empty', '')),
            ('  ', ('empty', '')),
            ('1 +', ('incomplete', '')),
            ('(1 + 2', ('parenthesis', '')),
            ('1 + 2)', ('unexpected', ')')),
            ('2 area', ('unexpected', 'area')),
            ('1,5 * 2', ('unexpected', ',')),
            ('* 2', ('unexpected', '*')),
            ('1 < 2 < 3', ('unexpected', '<')),
            ('10 % 2', ('character', '%')),
            ("'text'", ('character', "'")),
            ('sum(1, 2)', ('unknown_function', 'sum')),
            ('round + 1', ('function_alone', 'round')),
            ('if(1, 2)', ('arguments', 'if')),
            ('ceil()', ('arguments', 'ceil')),
            ('1' * 1001, ('too_long', '')),
            ('(' * 400 + '1' + ')' * 400, ('too_long', '')),
            ('-' * 500 + '1' + '^1' * 200, ('too_long', '')),
            ('1' + '+1' * 400, ('too_long', '')),
        ):
            with self.subTest(formula=formula[:30]):
                self.assertEqual(self._get_error(formula), expected)

    def test_errors_of_the_numbers(self):
        self.assertEqual(self._get_error('1 / 0')[0], 'division')
        self.assertEqual(self._get_error('0 ^ -1')[0], 'not_a_number')
        self.assertEqual(self._get_error('(-8) ^ 0.5')[0], 'not_a_number')
        self.assertEqual(self._get_error('10 ^ 999')[0], 'not_a_number')
        self.assertEqual(self._get_error('9' * 400)[0], 'not_a_number')
        self.assertEqual(self._calculate('10 ^ 15'), 1e15)
        self.assertEqual(self._get_error('10 ^ 15 + 1')[0], 'not_a_number')
        self.assertEqual(self._get_error('-(10 ^ 16)')[0], 'not_a_number')
        self.assertEqual(self._get_error('9' * 16)[0], 'not_a_number')
        self.assertEqual(self._get_error('1000 * (1 + 0.05) ^ months', months=14400.0)[0], 'not_a_number')
        self.assertEqual(self._get_error('a', a=1e16)[0], 'not_a_number')
        self.assertEqual(self._get_error('a + 1', a=None), ('no_value', 'a'))

    def test_nothing_else_can_be_run(self):
        """ There are no attributes, texts, assignments or functions of Python. """
        for formula in ('__import__(1)', 'a.b', 'a[0]', 'lambda: 1', 'a := 1', '{1}', 'open(1)', 'a = b = 1'):
            with self.subTest(formula=formula), self.assertRaises(FormulaError):
                parse(formula)

    def test_names(self):
        self.assertEqual(get_names(parse('if(A > 1, b_2, round(c)) + a')), {'a', 'b_2', 'c'})
