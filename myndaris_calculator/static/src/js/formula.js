/**
 * Calculates the formulas for the live results. The server has already read and checked them, and
 * sends each one as a tree of lists: ["+", 2, ["name", "area"]]. The rules are the same ones as in
 * tools/formula.py, where they are explained.
 */

const MARGIN = 1e-9;
const MAX_RESULT = 1e15;

/** There is no result, as in a division by zero. */
export class FormulaError extends Error {}

function checkSize(number) {
    if (!(Math.abs(number) <= MAX_RESULT)) {
        throw new FormulaError(number);
    }
    return number;
}

export function isTrue(number) {
    return Math.abs(number) > MARGIN;
}

export function roundHalfUp(number, decimals = 0) {
    const factor = Math.pow(10, Math.max(-9, Math.min(9, Math.trunc(decimals))));
    return (Math.sign(number) * Math.floor(Math.abs(number) * factor + 0.5 + MARGIN)) / factor;
}

function compare(accepts) {
    return (left, right) => {
        const difference = left - right;
        return Number(accepts(Math.abs(difference) < MARGIN ? 0 : difference));
    };
}

const OPERATIONS = {
    "+": (left, right) => left + right,
    "-": (left, right) => left - right,
    "*": (left, right) => left * right,
    "/": (left, right) => left / right,
    "^": Math.pow,
    negative: (number) => -number,
    "<": compare((difference) => difference < 0),
    "<=": compare((difference) => difference <= 0),
    ">": compare((difference) => difference > 0),
    ">=": compare((difference) => difference >= 0),
    "=": compare((difference) => difference === 0),
    "<>": compare((difference) => difference !== 0),
    min: Math.min,
    max: Math.max,
    round: roundHalfUp,
    ceil: (number) => Math.ceil(number - MARGIN),
    floor: (number) => Math.floor(number + MARGIN),
    abs: Math.abs,
    not: (number) => Number(!isTrue(number)),
};

/**
 * @param {number|Array} tree
 * @param {Map<string, number|null>} values the number of each name, or null if it has none
 * @returns {number}
 * @throws {FormulaError}
 */
export function evaluate(tree, values) {
    if (!Array.isArray(tree)) {
        return tree;
    }
    const [operation, ...args] = tree;
    switch (operation) {
        case "name": {
            const value = values.get(args[0]) ?? null;
            if (value === null) {
                throw new FormulaError(args[0]);
            }
            return checkSize(value);
        }
        case "if":
            return evaluate(isTrue(evaluate(args[0], values)) ? args[1] : args[2], values);
        case "and":
            return Number(args.every((arg) => isTrue(evaluate(arg, values))));
        case "or":
            return Number(args.some((arg) => isTrue(evaluate(arg, values))));
    }
    return checkSize(OPERATIONS[operation](...args.map((arg) => evaluate(arg, values))) + 0);
}
