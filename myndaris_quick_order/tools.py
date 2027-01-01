import csv
import io
import re

# The cart of the shop does not need more, and bigger numbers are typing mistakes or barcodes.
MAX_QUANTITY = 999999
NUMBER_RE = re.compile(r'[+-]?[\d.,]*\d[\d.,]*')
DIGITS_RE = re.compile(r'[+-]?\d*\.?\d+|[+-]?\d+\.')
BLANKS_RE = re.compile(r"[\s'’\u00a0\u202f]")
WHOLE_RE = re.compile(r'[+-]?(?:\d+|\d{1,3}(?:[.,]\d{3})+)')
THOUSANDS_RE = re.compile(r'[+-]?\d{1,3}(?:[.,]\d{3})+')
# A number and a word: "10 pcs".
UNIT_RE = re.compile(r"([+-]?\d[\d.,\s'’\u00a0\u202f]*)([^\W\d_]{1,12})\.?")
# Words that only say that the number counts units. Any other one, such as "boxes", can mean something else.
UNIT_WORDS = {
    'u', 'un', 'unit', 'units', 'pc', 'pcs', 'piece', 'pieces', 'x', 'ea', 'each', 'ud', 'uds', 'unidad', 'unidades',
    'pza', 'pzas', 'pieza', 'piezas', 'unité', 'unités', 'pièce', 'pièces', 'st', 'stk', 'stück', 'stuk', 'stuks',
    'unità', 'pz', 'pezzo', 'pezzi', 'unidade', 'peça', 'peças', 'unitat', 'unitats', 'peces',
}

# Titles that are recognised in the first line of a list, in the languages of the module and in the most common ones.
QUANTITY_TITLES = {
    'qty', 'quantity', 'quantities', 'units', 'pcs', 'cantidad', 'cantidades', 'cant', 'uds', 'unidades', 'quantité',
    'qté', 'menge', 'anzahl', 'stück', 'quantità', 'qta', 'quantidade', 'qtd', 'quant', 'quantitat', 'aantal',
}
REFERENCE_TITLES = {
    'ref', 'reference', 'sku', 'code', 'item', 'item number', 'part number', 'product code', 'product reference',
    'internal reference', 'referencia', 'referencia interna', 'codigo', 'código', 'référence', 'artikelnummer',
    'artikel', 'codice', 'riferimento', 'referência', 'referència', 'codi', 'referentie',
}
BARCODE_TITLES = {'barcode', 'ean', 'ean13', 'gtin', 'upc', 'código de barras', 'codigo de barras'}
NAME_TITLES = {'name', 'product', 'product name', 'description', 'nombre', 'producto', 'artículo', 'articulo',
               'descripción', 'descripcion', 'produit', 'nom', 'produkt', 'prodotto', 'nome', 'produto', 'producte'}


def parse_quantity(value, decimal_point='.', thousands_sep=','):
    """ Return the number written in a text, or None if it is not a number.

    Customers paste from spreadsheets in any language. A point or a comma separates the decimals, unless it can only
    separate the thousands or it does so in the language of the page: "1.000" is one thousand in Spanish and one in
    English.
    """
    text = BLANKS_RE.sub('', str(value))
    if len(text) > 30 or not NUMBER_RE.fullmatch(text):
        return None
    marks = {mark for mark in '.,' if mark in text}
    if len(marks) == 2:
        decimal = max(marks, key=text.rfind)
        text = text.replace('.' if decimal == ',' else ',', '').replace(',', '.')
    elif marks:
        mark = marks.pop()
        in_thousands = re.fullmatch(r'[+-]?\d{1,3}(?:%s\d{3})+' % re.escape(mark), text)
        if in_thousands and (text.count(mark) > 1 or (mark == thousands_sep and mark != decimal_point)):
            text = text.replace(mark, '')
        else:
            text = text.replace(',', '.')
    if not DIGITS_RE.fullmatch(text):
        return None
    number = float(text)
    return number if abs(number) <= MAX_QUANTITY else None


def _split_unit(text):
    """ Return the number and the word of a text such as "10 pcs". Without a word, return the same text. """
    match = UNIT_RE.fullmatch(text.strip())
    return (match[1], match[2].casefold()) if match else (text, '')


def read_quantity(value, decimal_point='.', thousands_sep=','):
    """ Read a quantity that may be written with its unit.

    :return: the number, or None if there is not any, and whether the customer could mean something else: "3 boxes" is
        read as 3, and "1.000" as one in the languages that write the decimals with a point
    """
    text, word = _split_unit(str(value))
    number = parse_quantity(text, decimal_point, thousands_sep)
    if number is None:
        return None, False
    in_thousands = THOUSANDS_RE.fullmatch(BLANKS_RE.sub('', text))
    return number, bool(word and word not in UNIT_WORDS) or bool(in_thousands and abs(number) < 1000)


def _is_quantity(cell, any_word=False):
    text, word = _split_unit(cell)
    return (not word or any_word or word in UNIT_WORDS) and parse_quantity(text) is not None


def _clean_title(cell):
    return ' '.join(cell.casefold().strip(' .:*#').split())


def _split_cells(text):
    """ Return the rows of the text as lists of cells. """
    sample = [line for line in text.split('\n') if line.strip()]
    delimiter = next((mark for mark in '\t;,' if any(mark in line for line in sample)), None)
    if not delimiter:
        return [[line.strip()] for line in sample]
    # A single quotation mark is the one of the inches, not the start of a quoted cell.
    quoting = csv.QUOTE_NONE if text.count('"') % 2 else csv.QUOTE_MINIMAL
    try:
        rows = list(csv.reader(io.StringIO(text), delimiter=delimiter, quoting=quoting))
    except csv.Error:
        rows = [line.split(delimiter) for line in sample]
    rows = [[' '.join(cell.split()) for cell in row] for row in rows]
    rows = [row for row in rows if any(row)]
    if delimiter == ',' and not any(_is_quantity(cell) for row in rows for cell in row):
        # Only names that contain commas.
        return [[', '.join(cell for cell in row if cell)] for row in rows]
    return rows


def _find_quantity_column(rows, columns):
    """ Return the column that most probably has the quantities, and whether there are others that could have them. """
    for any_word in (False, True):
        ranks = {}
        for column in columns:
            cells = [row[column] if column < len(row) else '' for row in rows]
            numbers = [cell for cell in cells if _is_quantity(cell, any_word)]
            if numbers:
                # Only numbers, except for the title. Among several, prices have decimals and, in the lists that the
                # customer fills in, the quantities are usually the last column.
                only_numbers = all(_is_quantity(cell, any_word) for cell in cells[1:] if cell)
                whole = all(WHOLE_RE.fullmatch(BLANKS_RE.sub('', _split_unit(cell)[0])) for cell in numbers)
                ranks[column] = (only_numbers, whole, column)
        if ranks:
            return max(ranks, key=ranks.get), sum(only_numbers for only_numbers, *_others in ranks.values()) > 1
    return None, False


def _find_columns(rows):
    """ Find the reference and the quantity of a list.

    :return: the positions of both, whether the first row has titles that are known, and whether the quantity could be
        in another column
    """
    titles = [_clean_title(cell) for cell in rows[0]]
    quantity = next((index for index, title in enumerate(titles) if title in QUANTITY_TITLES), None)
    reference = next((
        index for known in (REFERENCE_TITLES, BARCODE_TITLES, NAME_TITLES)
        for index, title in enumerate(titles) if title in known
    ), None)
    has_titles = quantity is not None or reference is not None
    is_doubtful = False
    if quantity is None:
        number = max(map(len, rows))
        quantity, is_doubtful = _find_quantity_column(
            rows, [index for index in range(number) if index != (reference or 0)])
        if quantity is None and reference is None and number > 1 and any(
                parse_quantity(row[0]) is not None for row in rows):
            # The quantity is written before the reference.
            quantity, reference = 0, 1
    if reference is None:
        reference = 1 if quantity == 0 else 0
    return reference, quantity, has_titles, is_doubtful


def _has_unknown_titles(rows, quantity_column):
    """ Return whether the first row seems to have titles, in words that are not in the lists of this file. """
    if len(rows) < 2 or quantity_column is None or quantity_column >= len(rows[0]):
        return False
    quantity = rows[0][quantity_column]
    return bool(quantity) and read_quantity(quantity)[0] is None and not any(map(_is_quantity, rows[0]))


def parse_lines(text, decimal_point='.', thousands_sep=','):
    """ Read a list of references and quantities copied from a spreadsheet or from a CSV file.

    :return: a dictionary with

        - lines: dictionaries with the `text` and the `quantity` as they are written
        - left_out: how many lines were left out because their quantity is zero or empty
        - title: the first line, if it is not in `lines` because it seems to have the titles but nobody can be sure
        - has_quantities: whether there is a quantity for each line, or only one column
        - doubtful_column: number of the column of the quantities, if there are others that could have them
    """
    answer = {'lines': [], 'left_out': 0, 'title': None, 'has_quantities': True, 'doubtful_column': False}
    rows = _split_cells(text.replace('\x00', '').replace('\ufeff', '').replace('\r\n', '\n').replace('\r', '\n'))
    if not rows:
        return answer
    reference_column, quantity_column, has_titles, is_doubtful = _find_columns(rows)
    has_unknown_titles = not has_titles and _has_unknown_titles(rows, quantity_column)
    if quantity_column is None:
        answer['has_quantities'] = max(map(len, rows)) == 1
    elif is_doubtful:
        answer['doubtful_column'] = quantity_column + 1
    for index, row in enumerate(rows[1:] if has_titles else rows):
        reference = row[reference_column] if reference_column < len(row) else ''
        if not reference:
            continue
        quantity = 1
        if quantity_column is not None:
            quantity = row[quantity_column] if quantity_column < len(row) else ''
            number, _is_doubtful = read_quantity(quantity, decimal_point, thousands_sep)
            if not quantity or (number is not None and number <= 0):
                answer['left_out'] += 1
                continue
        line = {'text': reference, 'quantity': quantity}
        if index == 0 and has_unknown_titles:
            answer['title'] = line
        else:
            answer['lines'].append(line)
    return answer
