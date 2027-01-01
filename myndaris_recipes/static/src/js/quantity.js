const FRACTIONS = [
    [0, ""],
    [1 / 8, "⅛"],
    [1 / 4, "¼"],
    [1 / 3, "⅓"],
    [1 / 2, "½"],
    [2 / 3, "⅔"],
    [3 / 4, "¾"],
    [1, ""],
];

/**
 * Write a recalculated quantity as a cook would measure it: "1½" spoons or eggs, 188 grams.
 *
 * @param {number} quantity
 * @param {boolean} withFractions
 * @param {string} lang
 */
export function formatQuantity(quantity, withFractions, lang) {
    if (withFractions && quantity > 1 / 16) {
        const whole = Math.floor(quantity);
        const rest = quantity - whole;
        const [value, sign] = FRACTIONS.reduce((best, item) =>
            Math.abs(item[0] - rest) < Math.abs(best[0] - rest) ? item : best
        );
        const total = whole + (value === 1 ? 1 : 0);
        return `${total || (sign ? "" : 0)}${sign}`;
    }
    return new Intl.NumberFormat(lang, {
        maximumFractionDigits: quantity >= 10 ? 0 : 2,
        useGrouping: false,
    }).format(quantity);
}
