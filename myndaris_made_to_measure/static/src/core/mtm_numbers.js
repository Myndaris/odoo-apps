/**
 * Number written by a person, with a comma or a point for the decimals.
 *
 * @param {string} text
 * @param {string} [thousandsSeparator] - with it, "1.200" is read as 1200 in the languages that write it like that
 * @returns {number|null}
 */
export function parseMtmNumber(text, thousandsSeparator = "") {
    let clean = String(text ?? "").replace(/[^\d.,-]/g, "");
    const comma = clean.lastIndexOf(",");
    const point = clean.lastIndexOf(".");
    if (comma >= 0 && point >= 0) {
        clean = clean.replaceAll(comma > point ? "." : ",", "");
    } else if (/^-?\d{1,3}([.,]\d{3})+$/.test(clean)) {
        const separator = comma >= 0 ? "," : ".";
        if (separator === thousandsSeparator || clean.split(separator).length > 2) {
            clean = clean.replaceAll(separator, "");
        }
    }
    const number = parseFloat(clean.replace(",", "."));
    return Number.isFinite(number) ? number : null;
}

/**
 * Measure written by a person. "1.200" can be 1200 mm or 1.2 m: between the two, the one that the product accepts.
 *
 * @param {string} text
 * @param {string} thousandsSeparator
 * @param {number} min
 * @param {number} max
 * @returns {number|null}
 */
export function parseMtmMeasure(text, thousandsSeparator, min, max) {
    const numbers = [parseMtmNumber(text, thousandsSeparator), parseMtmNumber(text)];
    return numbers.find((number) => number && number >= min && number <= max) ?? numbers[0];
}

/**
 * Number without useless zeros, ready to be edited.
 */
export function formatMtmNumber(number, decimalPoint = ".") {
    return number || number === 0 ? String(Number(number.toFixed(4))).replace(".", decimalPoint) : "";
}
