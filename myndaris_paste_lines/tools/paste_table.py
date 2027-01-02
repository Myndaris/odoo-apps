"""Reads the tables that people paste or upload. Nothing here needs the database."""
import io
import re
import unicodedata
import zipfile

MAX_ROWS = 1000
MAX_COLUMNS = 30
MAX_CELL = 2000
MAX_TEXT = 1_000_000
MAX_FILE = 5 * 1024 * 1024
MAX_UNZIPPED = 80 * 1024 * 1024

SEPARATORS = {'tab': '\t', 'semicolon': ';', 'comma': ',', 'pipe': '|'}
OTHER_SEPARATORS = ('spaces', 'email', 'none')

KINDS = ('reference', 'barcode', 'name', 'quantity', 'unit', 'price', 'discount', 'description', 'ignore')

# Titles that people use for each column, without accents or punctuation
HEADERS = {
    'reference': (
        'ref', 'reference', 'internal reference', 'product reference', 'default code', 'code', 'product code', 'item code',
        'item no', 'item number', 'part no', 'part number', 'article no', 'article number', 'sku', 'vendor code',
        'vendor product code', 'supplier code', 'referencia', 'referencia interna', 'codigo', 'cod', 'codigo articulo',
        'codigo producto', 'cod articulo', 'ref articulo', 'ref proveedor', 'codigo proveedor', 'reference interne',
        'code article', 'artikelnummer', 'artikelnr', 'art nr', 'artnr', 'codice', 'codice articolo', 'codigo interno', 'artikelcode',
    ),
    'barcode': (
        'barcode', 'bar code', 'ean', 'ean13', 'ean 13', 'ean8', 'gtin', 'upc', 'isbn', 'codigo de barras', 'codigo barras',
        'code barres', 'code barre', 'strichcode', 'codice a barre',
    ),
    'name': (
        'name', 'product', 'product name', 'item', 'item name', 'article', 'article name', 'producto', 'nombre', 'nombre producto',
        'nombre del producto', 'articulo', 'concepto', 'material', 'produit', 'nom', 'designation', 'artikel', 'bezeichnung',
        'produkt', 'prodotto', 'articolo', 'nome', 'produto', 'artigo', 'omschrijving',
    ),
    'quantity': (
        'quantity', 'qty', 'quant', 'order qty', 'ordered', 'units', 'units ordered', 'cantidad', 'cant', 'cdad', 'uds', 'unidades',
        'pedido', 'quantite', 'qte', 'menge', 'anzahl', 'quantita', 'qta', 'quantidade', 'qtd', 'qtde', 'aantal',
    ),
    'unit': (
        'unit', 'uom', 'unit of measure', 'units of measure', 'measure', 'packaging', 'unidad', 'ud', 'um', 'udm', 'unidad de medida', 'medida', 'formato',
        'unite', 'einheit', 'unita', 'unidade', 'eenheid',
    ),
    'price': (
        'price', 'unit price', 'price unit', 'net price', 'cost', 'unit cost', 'rate', 'precio', 'precio unitario', 'precio unidad',
        'precio ud', 'precio unit', 'precio neto', 'p unit', 'p unitario', 'pvp', 'coste', 'tarifa', 'prix', 'prix unitaire', 'pu',
        'preis', 'einzelpreis', 'stuckpreis', 'prezzo', 'prezzo unitario', 'preco', 'preco unitario', 'prijs',
    ),
    'discount': (
        'discount', 'disc', 'descuento', 'dto', 'dcto', 'desc %', 'remise', 'rabatt', 'sconto', 'desconto', 'korting',
    ),
    'description': (
        'description', 'notes', 'note', 'comment', 'comments', 'remarks', 'descripcion', 'notas', 'nota', 'comentario', 'comentarios',
        'observaciones', 'remarque', 'commentaire', 'beschreibung', 'bemerkung', 'descrizione', 'descricao', 'observacoes',
    ),
    'ignore': (
        'no', 'n', 'line', 'pos', 'position', 'linea', 'total', 'subtotal', 'amount', 'line total', 'importe', 'total linea', 'montant',
        'betrag', 'importo', 'gesamt', 'tax', 'taxes', 'vat', 'iva', 'tva', 'mwst', 'date', 'fecha', 'stock', 'status', 'estado',
    ),
}
_KIND_BY_TITLE = {title: kind for kind, titles in HEADERS.items() for title in titles}
_TOTAL_WORDS = {'total', 'subtotal', 'amount', 'importe', 'montant', 'betrag', 'importo'}
# Only these titles, and not the ones of the notes, are often over the names of the products
_DESCRIPTION_WORDS = {'description', 'descripcion', 'beschreibung', 'descrizione', 'descricao'}

# The row with the total of a list only has words like these, and numbers
_TOTAL_ROWS = {
    'total', 'totals', 'totales', 'totale', 'totaal', 'subtotal', 'suma', 'importe', 'imponible', 'iva', 'vat', 'tva', 'mwst', 'tax', 'taxes',
    'gesamt', 'gesamtbetrag', 'gesamtsumme', 'summe', 'zwischensumme',
}
_TOTAL_STARTS = _TOTAL_ROWS | {'sub', 'grand', 'base'}
_TOTAL_DETAILS = _TOTAL_STARTS | {
    'amount', 'price', 'net', 'gross', 'order', 'general', 'neto', 'bruto', 'pedido', 'with', 'without', 'incl', 'excl', 'inc', 'ex', 'included',
    'con', 'sin', 'incluido', 'eur', 'usd', 'gbp',
}

# Ways of writing the most common units: {external id in the "uom" module: texts}
UNIT_ALIASES = {
    'product_uom_unit': ('u', 'un', 'ud', 'uds', 'unit', 'units', 'unidad', 'unidades', 'pc', 'pcs', 'pce', 'piece', 'pieces', 'pieza',
                         'piezas', 'pza', 'pzas', 'pz', 'ea', 'each', 'st', 'stk', 'stuck', 'unite', 'unites', 'unita', 'pezzi', 'unidade'),
    'product_uom_dozen': ('dz', 'doz', 'dozen', 'dozens', 'docena', 'docenas', 'douzaine', 'dutzend', 'dozzina'),
    'product_uom_kgm': ('kg', 'kgs', 'kilo', 'kilos', 'kilogram', 'kilograms', 'kilogramo', 'kilogramos'),
    'product_uom_gram': ('g', 'gr', 'grs', 'gram', 'grams', 'gramo', 'gramos'),
    'product_uom_ton': ('t', 'tn', 'ton', 'tons', 'tonne', 'tonelada', 'toneladas'),
    'product_uom_litre': ('l', 'lt', 'lts', 'ltr', 'liter', 'liters', 'litre', 'litres', 'litro', 'litros'),
    'product_uom_meter': ('m', 'mt', 'mts', 'ml', 'meter', 'meters', 'metre', 'metres', 'metro', 'metros'),
    'product_uom_cm': ('cm', 'cms', 'centimetro', 'centimetros'),
    'product_uom_millimeter': ('mm', 'milimetro', 'milimetros'),
    'uom_square_meter': ('m2', 'm²', 'sqm'),
    'product_uom_cubic_meter': ('m3', 'm³', 'cbm'),
    'product_uom_hour': ('h', 'hr', 'hrs', 'hour', 'hours', 'hora', 'horas'),
    'product_uom_day': ('d', 'day', 'days', 'dia', 'dias', 'jornada', 'jornadas'),
}
UNIT_BY_ALIAS = {alias: xmlid for xmlid, aliases in UNIT_ALIASES.items() for alias in aliases}

_INVISIBLE = dict.fromkeys(
    [*(code for code in range(32) if code not in (9, 10, 13)), 0x7F, 0xAD, 0x180E, *range(0x200B, 0x2010), *range(0x202A, 0x202F),
     *range(0x2060, 0x2065), 0xFEFF])
_SPACES = re.compile(r'[^\S\n]+')
_QUOTED_CELL = {
    mark: re.compile(r'"([^"]*(?:""[^"]*)*)"[^\S\n\t]*(?=%s|\n|\Z)' % re.escape(mark)) for mark in SEPARATORS.values()
}
_NO_CENTS = re.compile(r'(?<=\d)([.,])[-–—]+(?!\s*\d)')  # 12,- and 5.-
_NUMBER = re.compile(r"[+\-]?\d[\d.,' ]*(?:[eE][+\-]?\d+)?|[+\-]?[.,]\d+")
_CURRENCY_CODES = frozenset(
    'EUR USD GBP CHF MXN ARS COP CLP PEN UYU BRL CAD AUD NZD INR JPY CNY SEK NOK DKK PLN CZK HUF RON TRY ZAR AED SAR MAD US R RS KR'.split())
_SEVERAL_SPACES = re.compile(r'\t+| {2,}')
_BULLET = re.compile(r'^[-–•·*]\s+')
# Lines of an e-mail: "10 x ABC-1", "ABC-1 x 10", "ABC-1: 10", "ABC-1 10", "10 office chairs"
_QUANTITY_FIRST = re.compile(r'^(?!0\d)(\d{1,5}(?:[.,]\d+)?)\s*(?:[x×*]|uds?\.?|pcs?\.?|units?(?: of)?|unidades(?: de)?)\s+(.+)$', re.I)
# "Desk 160 x 80" has its size, and not a quantity
_QUANTITY_AFTER_X = re.compile(
    r'^(?!.*\s\d+(?:[.,]\d+)?\s+[x×*])(.+?)\s+[x×*]\s*(\d+(?:[.,]\d+)?)(?:\s*(?:uds?|pcs?|units?|unidades)\.?)?$', re.I)
_QUANTITY_AFTER_COLON = re.compile(r'^(.+?)\s*[:=]\s*(\d+(?:[.,]\d+)?)(?:\s*(?:uds?|pcs?|units?|unidades)\.?)?$', re.I)
_QUANTITY_AFTER_CODE = re.compile(r'^(\S+)\s+(\d+)(?:\s*(?:uds?|pcs?|units?|unidades)\.?)?$', re.I)
_QUANTITY_BEFORE_TEXT = re.compile(r'^([1-9]\d{0,2})\s+([^\W\d].*)$')
# (pattern, whether the text goes before the quantity, whether one line is enough to know that the list is written like this)
_PHRASES = (
    (_QUANTITY_FIRST, False, True), (_QUANTITY_AFTER_X, True, True), (_QUANTITY_AFTER_COLON, True, True),
    (_QUANTITY_AFTER_CODE, True, False), (_QUANTITY_BEFORE_TEXT, False, False),
)


class PasteError(Exception):
    """What was pasted or uploaded cannot be read. The argument is a code, not a text."""


def clean(value):
    """Text without invisible characters, double spaces or blank lines."""
    text = str(value or '').translate(_INVISIBLE).replace('\r\n', '\n').replace('\r', '\n')
    lines = (_SPACES.sub(' ', line).strip() for line in text.split('\n'))
    return '\n'.join(line for line in lines if line)


def simplify(text):
    """Lower case, without accents or punctuation, to compare titles and units."""
    text = unicodedata.normalize('NFKD', clean(text).lower())
    text = ''.join(char for char in text if not unicodedata.combining(char))
    return ' '.join(re.sub(r'\([^)]*\)|[\W_]+', ' ', text).split())


# ----- Text -----

def split_cells(text, mark):
    """Rows of cells, also when a cell has line breaks between quotation marks as spreadsheets write them.
    A quotation mark that is not closed, such as the one of a 1/2" pipe, is part of the text."""
    quoted = _QUOTED_CELL[mark]
    plain = re.compile(r'[^\n%s]*' % re.escape(mark))
    rows, row, position = [], [], 0
    while position <= len(text):
        match = quoted.match(text, position)
        if match:
            row.append(match[1].replace('""', '"'))
        else:
            match = plain.match(text, position)
            row.append(match[0])
        position = match.end()
        if position >= len(text) or text[position] == '\n':
            rows.append(row)
            row = []
        position += 1
    return rows


def _split_phrases(lines):
    """Product and quantity of the lines of an e-mail, and whether they really look like that."""
    rows, found, is_clear = [], 0, False
    for line in lines:
        line = _BULLET.sub('', clean(line[:MAX_CELL])).rstrip(' ,;')
        for pattern, text_first, is_enough in _PHRASES:
            match = pattern.match(line)
            if match:
                rows.append([match[1], match[2]] if text_first else [match[2], match[1]])
                found += 1
                is_clear = is_clear or is_enough
                break
        else:
            rows.append([line, ''])
    return rows, is_clear or (found > 0 and found >= 0.6 * len(rows))


def find_separator(text, is_csv=False):
    lines = [line for line in text.split('\n') if line.strip()][:200]
    if any('\t' in line for line in lines):
        return 'tab'
    for name in ('semicolon', 'pipe'):
        if sum(SEPARATORS[name] in line for line in lines) >= 0.6 * len(lines):
            return name
    if not is_csv and sum(bool(re.search(r'\S {2,}\S', line)) for line in lines) >= 0.6 * len(lines):
        return 'spaces'
    # A comma between two digits is probably a decimal
    if lines and all(re.search(r',' if is_csv else r'(?<!\d),|,(?!\d)', line) for line in lines):
        sizes = {len(row) for row in split_cells('\n'.join(lines), ',')}
        if is_csv or len(sizes) == 1:
            return 'comma'
    return 'none'


def read_text(text, separator=None, is_csv=False):
    """Rows of a pasted text, and the name of the separator."""
    if len(text) > MAX_TEXT:
        raise PasteError('too_long')
    text = text.translate(_INVISIBLE).replace('\r\n', '\n').replace('\r', '\n').replace('\u00a0', ' ').strip('\n')
    separator = separator if separator in (*SEPARATORS, *OTHER_SEPARATORS) else None
    automatic = not separator
    separator = separator or find_separator(text, is_csv)
    if separator == 'spaces':
        rows = [_SEVERAL_SPACES.split(line.strip()) for line in text.split('\n')]
    elif separator in ('email', 'none'):
        lines = [line for line in text.split('\n') if line.strip()]
        phrases, is_email = _split_phrases(lines)
        if separator == 'email' or (automatic and is_email):
            rows, separator = phrases, 'email'
        else:
            rows = [[line] for line in lines]
    else:
        rows = split_cells(text, SEPARATORS[separator])
    return tidy(rows), separator


def tidy(rows):
    """Clean cells in rows of the same length, without empty rows or empty columns."""
    result = []
    for row in rows:
        row = [clean(cell)[:MAX_CELL] for cell in row[:MAX_COLUMNS]]
        if any(row):
            result.append(row)
            if len(result) > MAX_ROWS:
                raise PasteError('too_many_rows')
    used = [index for index in range(max(map(len, result), default=0)) if any(len(row) > index and row[index] for row in result)]
    return [[row[index] if index < len(row) else '' for index in used] for row in result]


# ----- Files -----

def read_file(content, file_name, separator=None, sheet=None):
    """Rows of a CSV or XLSX file, the separator, and the names of the sheets with the one that was read."""
    if len(content) > MAX_FILE:
        raise PasteError('file_too_big')
    if content[:4] == b'PK\x03\x04':
        rows, sheets, sheet = _read_xlsx(content, sheet)
        return rows, 'none', sheets, sheet
    if content[:4] == b'\xd0\xcf\x11\xe0' or str(file_name or '').lower().endswith(('.xls', '.ods', '.pdf', '.numbers')):
        raise PasteError('bad_format')
    rows, separator = read_text(_decode(content), separator, is_csv=True)
    return rows, separator, [], 0


def _decode(content):
    encodings = ['utf-8-sig', 'cp1252']
    if content[:2] in (b'\xff\xfe', b'\xfe\xff'):
        encodings = ['utf-16']
    elif b'\x00' in content:
        raise PasteError('bad_format')
    for encoding in encodings:
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    return content.decode('latin-1')


def _read_xlsx(content, sheet):
    try:
        from openpyxl import load_workbook  # noqa: PLC0415 - only needed for this kind of file
    except ImportError as error:
        raise PasteError('no_xlsx') from error
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            if sum(info.file_size for info in archive.infolist()) > MAX_UNZIPPED:
                raise PasteError('file_too_big')
        book = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        try:
            sheets = book.worksheets
            number = sheet if isinstance(sheet, int) and 0 <= sheet < len(sheets) else None
            if number is None:
                number = sheets.index(book.active) if book.active in sheets else 0
            rows = []
            for cells in sheets[number].iter_rows(max_col=MAX_COLUMNS, max_row=MAX_ROWS * 20):
                row = [_cell_text(cell) for cell in cells]
                if any(row):
                    rows.append(row)
                    if len(rows) > MAX_ROWS:
                        raise PasteError('too_many_rows')
            return tidy(rows), [item.title for item in sheets], number
        finally:
            book.close()
    except PasteError:
        raise
    except Exception as error:  # noqa: BLE001 - a damaged file can fail in many ways inside the library
        raise PasteError('bad_format') from error


def _cell_text(cell):
    value = cell.value
    if value is None or isinstance(value, bool):
        return '' if value is None else str(value)
    if isinstance(value, float):
        value = int(value) if value.is_integer() and abs(value) < 1e15 else float(f'{value:.12g}')
    if isinstance(value, int | float):
        number_format = str(getattr(cell, 'number_format', '') or '')
        if isinstance(value, int) and re.fullmatch(r'0{2,}', number_format):
            return str(value).zfill(len(number_format))  # a reference such as 00123 shown with a format
        if '%' in number_format:
            return f'{value * 100:.12g}%'
        return format(value, 'f').rstrip('0').rstrip('.') if isinstance(value, float) else str(value)
    return str(value)


# ----- Numbers -----

def _split_number(text):
    """The only number of a text and what goes before and after it."""
    text = clean(text).replace('\u2212', '-').replace('\u2019', "'")
    text = _NO_CENTS.sub(r'\g<1>00', text)
    matches = list(_NUMBER.finditer(text))
    if len(matches) != 1:
        return None
    number = matches[0][0].strip(" '")
    before, after = text[:matches[0].start()].strip(), text[matches[0].end():].strip()
    if number.endswith(('.', ',')):
        number = number[:-1]
    if before.endswith('(') and after.startswith(')'):
        before, after, number = before[:-1].strip(), after[1:].strip(), f'-{number}'
    if before.startswith('-') and not number.startswith('-'):  # -€5
        before, number = before[1:].strip(), f'-{number}'
    if after.startswith('-') or after == '-':  # 5-
        after, number = after[1:].strip(), f'-{number}'
    return before, number, after


def _shape(number):
    """What the separators of a number say by themselves: ('.' or ',' as the decimal one, '' without decimals, None if unknown)."""
    digits = re.sub(r"[+\-' ]", '', number)
    points, commas = digits.count('.'), digits.count(',')
    if points and commas:
        decimal = '.' if digits.rfind('.') > digits.rfind(',') else ','
        return decimal if digits.count(decimal) == 1 else 'bad'
    if not points and not commas:
        return ''
    mark = '.' if points else ','
    if points + commas > 1:
        return ('thousands' + mark) if re.fullmatch(r'\d{1,3}(?:[.,]\d{3})+', digits) else 'bad'
    whole, rest = digits.split(mark)
    if len(rest) != 3 or len(whole) > 3 or whole in ('', '0'):
        return mark
    return None


def parse_number(text, decimal='.'):
    """(number, doubtful, before, after). The number is None when the text is not one number.
    It is doubtful when 1.234 can be read in two ways."""
    parts = _split_number(text)
    if not parts:
        return None, False, '', ''
    before, number, after = parts
    shape = _shape(number) if 'e' not in number.lower() else '.'
    if shape == 'bad':
        return None, False, '', ''
    doubtful = shape is None
    mark = decimal if doubtful else (shape if shape in ('.', ',') else None)
    digits = re.sub(r"[' ]", '', number)
    for other in '.,':
        digits = digits.replace(other, '.' if other == mark else '') if other != mark or mark != '.' else digits
    try:
        return float(digits), doubtful, before, after
    except ValueError:
        return None, False, '', ''


def is_currency(text):
    """Whether the text next to a number is a currency: €, US$, EUR…"""
    letters = re.sub(r'[\W_]', '', text).upper()
    return not letters or letters in _CURRENCY_CODES


def is_number(text):
    """Whether a cell is a number, with its currency or its unit at most. CH-01 is not."""
    number, _doubtful, before, after = parse_number(text)
    return number is not None and len(after) <= 8 and (is_currency(before) or before.lower() == 'x') and not before.endswith('-')


def find_decimal(texts):
    """Decimal separator that the numbers show by themselves, or None."""
    votes = {'.': 0, ',': 0}
    for text in texts:
        parts = _split_number(text)
        shape = _shape(parts[1]) if parts and 'e' not in parts[1].lower() else None
        if shape in votes:
            votes[shape] += 1
        elif shape in ('thousands.', 'thousands,'):
            votes[',' if shape[-1] == '.' else '.'] += 1
    if votes['.'] == votes[',']:
        return None
    return max(votes, key=votes.get)


# ----- Columns -----

def title_kind(title, own_titles=None):
    """Kind of column of a title, or None, and whether the title is exactly a known one or only has it at its beginning or end.
    `own_titles` adds the titles in the language of the user."""
    if clean(title) == '%':
        return 'discount', True
    simple = simplify(title)
    titles = {**_KIND_BY_TITLE, **(own_titles or {})}
    if simple in titles:
        return titles[simple], True
    words = simple.split()
    if _TOTAL_WORDS & set(words):
        return 'ignore', False
    if len(words) > 5 or re.search(r'\d{2}', title):
        return None, False
    for size in range(len(words) - 1, 0, -1):
        for part in (words[:size], words[-size:]):
            kind = titles.get(' '.join(part))
            if kind and kind != 'ignore' and len(' '.join(part)) > 1:
                return kind, False
    return None, False


def find_header(rows, own_titles=None, has_products=None):
    """Position of the row with the titles of the columns (-1 without titles) and the kind of each column, None if it is not known.
    A row of the list must not be taken for the titles, because it would be lost: the titles do not have numbers, and
    `has_products` is asked whether the cells that are not exactly a title are products."""
    for position, row in enumerate(rows[:10]):
        if any(map(is_number, row)):
            continue
        titles = [title_kind(cell, own_titles) for cell in row]
        kinds = [kind for kind, _is_exact in titles]
        known = {kind for kind in kinds if kind and kind != 'ignore'}
        exact = {kind for kind, is_exact in titles if is_exact and kind != 'ignore'}
        if not (len(exact) >= 2 or (position == 0 and (len(known) >= 2 or (exact and len(row) == 1)))):
            continue
        others = [cell for cell, (_kind, is_exact) in zip(row, titles, strict=True) if cell and not is_exact]
        if others and has_products and has_products(others):
            continue
        if 'name' not in known:
            # Most lists have the name of the product under "Description"
            for index, cell in enumerate(row):
                if kinds[index] == 'description' and _DESCRIPTION_WORDS & set(simplify(cell).split()):
                    kinds[index] = 'name'
                    break
        return position, _without_repeated(kinds)
    return -1, []


def _without_repeated(kinds):
    seen, result = set(), []
    for kind in kinds:
        result.append('ignore' if kind in seen and kind not in (None, 'description') else kind)
        seen.add(kind)
    return result


def guess_columns(rows, known_products=(), known_names=(), known_units=()):
    """Kind of each column of a table without titles. `known_…` are texts that exist in the database, in lower case."""
    columns = [[cell for cell in column if cell] for column in zip(*rows[:50], strict=True)]
    kinds = [None] * len(columns)
    shares = []
    for column in columns:
        total = len(column) or 1
        shares.append({
            'products': sum(cell.lower() in known_products for cell in column) / total,
            'names': sum(cell.lower() in known_names for cell in column) / total,
            'units': sum(simplify(cell) in known_units for cell in column) / total,
            'numbers': sum(map(is_number, column)) / total,
            'codes': sum(bool(re.fullmatch(r'0\d+|\d{7,}', cell)) for cell in column) / total,
            'words': sum(' ' not in cell and bool(re.search(r'\d', cell)) for cell in column) / total,
            'percent': sum(cell.endswith('%') for cell in column) / total,
            'money': sum(any(unicodedata.category(char) == 'Sc' for char in cell) for cell in column) / total,
            'whole': sum(bool(re.fullmatch(r'\d{1,5}', cell)) for cell in column) / total,
            'length': sum(map(len, column)) / total,
        })

    def choose(kind, condition, order=lambda share: 0):
        options = [index for index, share in enumerate(shares) if kinds[index] is None and columns[index] and condition(share)]
        if kind not in kinds and options:
            kinds[max(options, key=lambda index: order(shares[index]))] = kind

    def is_text(share):
        return share['numbers'] < 0.5

    def is_quantity(share):
        return share['whole'] >= 0.6 and share['codes'] < 0.6 and share['products'] < 0.3 and not share['money'] and not share['percent']

    # A first column with 1, 2, 3… has the number of each row, if there is another one with the quantities
    numbers = columns[0]
    if len(numbers) > 2 and numbers == [str(number + 1) for number in range(len(numbers))] and any(map(is_quantity, shares[1:])):
        kinds[0] = 'ignore'
    choose('reference', lambda share: share['products'] >= 0.3, lambda share: share['products'])
    choose('name', lambda share: share['names'] >= 0.3, lambda share: share['names'])
    choose('discount', lambda share: share['percent'] >= 0.6)
    choose('unit', lambda share: share['units'] >= 0.6)
    choose('reference', lambda share: share['codes'] >= 0.6)
    choose('reference', lambda share: share['words'] >= 0.6 and is_text(share))
    choose('name', is_text, lambda share: share['length'])
    choose('reference', lambda share: is_text(share) and share['length'] < 25)
    choose('quantity', lambda share: share['whole'] >= 0.6 and not share['money'])
    choose('price', lambda share: share['money'] >= 0.6)
    choose('quantity', lambda share: share['numbers'] >= 0.5 and not share['money'])
    choose('price', lambda share: share['numbers'] >= 0.5)
    return [kind or 'ignore' for kind in kinds]


def is_total(text):
    """Whether a text is the one of the total of a list: "Total", "VAT 21 %"… "Total Quartz 9000" can be a product."""
    words = simplify(text).split()
    return bool(words) and words[0] in _TOTAL_STARTS and bool(_TOTAL_ROWS & set(words)) and all(
        word.isdigit() or word in _TOTAL_DETAILS for word in words)


def is_code(text):
    """Whether a text looks like a reference (CH-01, GOMA) and not like words (Meeting room, Reception)."""
    words = text.split()
    has_digits = bool(re.search(r'\d', text))
    return has_digits if len(words) == 2 else len(words) == 1 and (has_digits or text.isupper())
