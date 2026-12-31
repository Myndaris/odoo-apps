""" The small language of the formulas.

A formula is read here, never with ``eval``, and becomes a tree of lists that only contain numbers,
names and the operations below. The browser receives that same tree for the live results, and
``static/src/js/formula.js`` calculates it with the same rules as ``evaluate``.
"""
import math
import re

MAX_LENGTH = 1000
MAX_DEPTH = 100
MAX_NESTING = 30
# Decimal numbers are not exact in a computer (0.1 + 0.2 is a bit more than 0.3). Without this
# margin, ceil(0.1 * 3 * 10) would be 4.
MARGIN = 1e-9
# Bigger numbers lose their decimals, and then their last figures: they are of no use in a calculator.
MAX_RESULT = 1e15

TOKEN_RE = re.compile(r"""
    \s*(?:
        (?P<number>\d+(?:\.\d+)?|\.\d+)
      | (?P<name>[A-Za-z_][A-Za-z0-9_]*)
      | (?P<sign><=|>=|<>|!=|==|[-+*/^(),;<>=])
      | (?P<other>\S)
    )""", re.VERBOSE)

COMPARISONS = {'<': '<', '<=': '<=', '>': '>', '>=': '>=', '=': '=', '==': '=', '<>': '<>', '!=': '<>'}

# Minimum and maximum number of values between the parentheses.
FUNCTIONS = {
    'min': (1, None),
    'max': (1, None),
    'round': (1, 2),
    'ceil': (1, 1),
    'floor': (1, 1),
    'abs': (1, 1),
    'if': (3, 3),
    'and': (1, None),
    'or': (1, None),
    'not': (1, 1),
}


class FormulaError(Exception):
    """ What is wrong in a formula: a code, and the piece of text it is about. """

    def __init__(self, code, text=''):
        super().__init__(code, text)
        self.code = code
        self.text = text


def parse(source):
    """ Read a formula.

    :param str source: what the user wrote
    :return: a number, or a list with the name of the operation and its arguments
    :raise FormulaError: if it is not well written
    """
    source = source or ''
    if len(source) > MAX_LENGTH:
        raise FormulaError('too_long')
    parser = _Parser(source)
    if not parser.tokens:
        raise FormulaError('empty')
    tree = parser.read_comparison()
    if parser.token:
        raise FormulaError('unexpected', parser.token[1])
    if _get_depth(tree) > MAX_DEPTH:
        raise FormulaError('too_long')
    return tree


def get_names(tree):
    """ Return the names of fields and results used in a formula. """
    names = set()
    pending = [tree]
    while pending:
        node = pending.pop()
        if isinstance(node, list):
            if node[0] == 'name':
                names.add(node[1])
            else:
                pending.extend(node[1:])
    return names


def evaluate(tree, values):
    """ Calculate a formula.

    :param tree: what ``parse`` returned
    :param dict values: the number of each name, or None if it could not be calculated
    :rtype: float
    :raise FormulaError: if there is no result, as in a division by zero
    """
    if not isinstance(tree, list):
        return tree
    operation, *arguments = tree
    if operation == 'name':
        value = values.get(arguments[0])
        if value is None:
            raise FormulaError('no_value', arguments[0])
        return _check_size(value)
    # These ones do not calculate all their arguments: if(b = 0, 0, a / b) must work.
    if operation == 'if':
        return evaluate(arguments[1] if is_true(evaluate(arguments[0], values)) else arguments[2], values)
    if operation == 'and':
        return float(all(is_true(evaluate(argument, values)) for argument in arguments))
    if operation == 'or':
        return float(any(is_true(evaluate(argument, values)) for argument in arguments))
    numbers = [evaluate(argument, values) for argument in arguments]
    try:
        # Adding zero turns -0 into 0.
        return _check_size(float(OPERATIONS[operation](*numbers)) + 0.0)
    except ZeroDivisionError:
        raise FormulaError('division') from None
    except (OverflowError, ValueError):
        raise FormulaError('not_a_number') from None


def round_half_up(number, decimals=0):
    """ Round as people do: 2.5 is 3, and 1.005 with two decimals is 1.01. """
    factor = math.pow(10, max(-9, min(9, math.trunc(decimals))))
    return math.copysign(math.floor(abs(number) * factor + 0.5 + MARGIN) / factor, number)


def is_true(number):
    return abs(number) > MARGIN


def _compare(accepts):
    def compare(left, right):
        difference = left - right
        return accepts(0 if abs(difference) < MARGIN else difference)
    return compare


OPERATIONS = {
    '+': lambda left, right: left + right,
    '-': lambda left, right: left - right,
    '*': lambda left, right: left * right,
    '/': lambda left, right: left / right,
    '^': math.pow,
    'negative': lambda number: -number,
    '<': _compare(lambda difference: difference < 0),
    '<=': _compare(lambda difference: difference <= 0),
    '>': _compare(lambda difference: difference > 0),
    '>=': _compare(lambda difference: difference >= 0),
    '=': _compare(lambda difference: difference == 0),
    '<>': _compare(lambda difference: difference != 0),
    'min': lambda *numbers: min(numbers),
    'max': lambda *numbers: max(numbers),
    'round': round_half_up,
    'ceil': lambda number: math.ceil(number - MARGIN),
    'floor': lambda number: math.floor(number + MARGIN),
    'abs': abs,
    'not': lambda number: not is_true(number),
}


def _check_size(number):
    """ Return the number, unless it is too big, infinite or not a number. """
    if not abs(number) <= MAX_RESULT:
        raise FormulaError('not_a_number')
    return number


def _get_depth(tree):
    depth = 0
    level = [tree]
    while level:
        depth += 1
        level = [child for node in level if isinstance(node, list) and node[0] != 'name' for child in node[1:]]
    return depth


class _Parser:
    """ One method for each level of priority, from the lowest one to the highest one. """

    def __init__(self, source):
        self.tokens = []
        for match in TOKEN_RE.finditer(source):
            kind, text = match.lastgroup, match[match.lastgroup]
            if kind == 'other':
                raise FormulaError('character', text)
            self.tokens.append((kind, text.lower()))
        self.position = 0
        self.nesting = 0

    @property
    def token(self):
        return self.tokens[self.position] if self.position < len(self.tokens) else None

    def accept(self, *signs):
        """ Go over the next sign if it is one of these, and return it. """
        if self.token and self.token[0] == 'sign' and self.token[1] in signs:
            self.position += 1
            return self.tokens[self.position - 1][1]
        return None

    def read_comparison(self):
        self.nesting += 1
        if self.nesting > MAX_NESTING:
            raise FormulaError('too_long')
        left = self.read_sum()
        sign = self.accept(*COMPARISONS)
        if sign:
            left = [COMPARISONS[sign], left, self.read_sum()]
        self.nesting -= 1
        return left

    def read_sum(self):
        left = self.read_product()
        while sign := self.accept('+', '-'):
            left = [sign, left, self.read_product()]
        return left

    def read_product(self):
        left = self.read_signed()
        while sign := self.accept('*', '/'):
            left = [sign, left, self.read_signed()]
        return left

    def read_signed(self):
        """ As in mathematics, the sign goes after the power: -2 ^ 2 is -4. """
        negative = False
        while sign := self.accept('+', '-'):
            negative ^= sign == '-'
        base = self.read_value()
        if self.accept('^'):
            self.nesting += 1
            if self.nesting > MAX_NESTING:
                raise FormulaError('too_long')
            base = ['^', base, self.read_signed()]
            self.nesting -= 1
        return ['negative', base] if negative else base

    def read_value(self):
        if not self.token:
            raise FormulaError('incomplete')
        kind, text = self.token
        if kind == 'number':
            self.position += 1
            return _check_size(float(text))
        if kind == 'name':
            self.position += 1
            if self.accept('('):
                return self.read_function(text)
            if text in FUNCTIONS:
                raise FormulaError('function_alone', text)
            return ['name', text]
        if self.accept('('):
            tree = self.read_comparison()
            self.close_parenthesis()
            return tree
        raise FormulaError('unexpected', text)

    def read_function(self, name):
        if name not in FUNCTIONS:
            raise FormulaError('unknown_function', name)
        arguments = []
        if not (self.token and self.token[1] == ')'):
            arguments.append(self.read_comparison())
            while self.accept(',', ';'):
                arguments.append(self.read_comparison())
        self.close_parenthesis()
        minimum, maximum = FUNCTIONS[name]
        if len(arguments) < minimum or (maximum and len(arguments) > maximum):
            raise FormulaError('arguments', name)
        return [name, *arguments]

    def close_parenthesis(self):
        if not self.token:
            raise FormulaError('parenthesis')
        if not self.accept(')'):
            raise FormulaError('unexpected', self.token[1])
