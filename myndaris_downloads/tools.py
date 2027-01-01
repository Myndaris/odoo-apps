import os
import re
import unicodedata

from babel.numbers import format_decimal

from odoo.tools.misc import babel_locale_parse, get_lang

MAX_ID = 2 ** 31 - 1

FILE_TYPES = [
    ('pdf', "PDF"),
    ('document', "Text document"),
    ('spreadsheet', "Spreadsheet"),
    ('presentation', "Presentation"),
    ('image', "Image"),
    ('drawing', "Technical drawing"),
    ('media', "Audio or video"),
    ('archive', "Compressed file"),
    ('software', "Software"),
    ('other', "Other"),
]

TYPE_EXTENSIONS = {
    'pdf': ('pdf',),
    'document': ('doc', 'docx', 'odt', 'rtf', 'txt', 'epub', 'pages', 'md'),
    'spreadsheet': ('xls', 'xlsx', 'xlsm', 'ods', 'csv', 'numbers'),
    'presentation': ('ppt', 'pptx', 'pps', 'ppsx', 'odp', 'key'),
    'image': ('jpg', 'jpeg', 'png', 'gif', 'webp', 'tif', 'tiff', 'bmp', 'svg', 'eps', 'ai', 'psd'),
    'drawing': ('dwg', 'dxf', 'step', 'stp', 'stl', 'igs', 'iges', 'ifc', 'rvt', 'rfa', '3ds', 'obj', 'skp'),
    'media': ('mp3', 'wav', 'ogg', 'm4a', 'mp4', 'mov', 'avi', 'webm', 'mkv'),
    'archive': ('zip', '7z', 'rar', 'gz', 'tar', 'tgz'),
    'software': ('exe', 'msi', 'dmg', 'pkg', 'deb', 'rpm', 'apk', 'appimage', 'iso', 'bin', 'hex', 'img'),
}
EXTENSION_TYPES = {extension: file_type for file_type, extensions in TYPE_EXTENSIONS.items() for extension in extensions}

# The only files that can be opened in the browser, always with this content type, whatever the file has inside.
# The rest are downloaded as unknown binary files, so that a web page or a drawing with a script never runs here.
INLINE_MIMETYPES = {
    'pdf': 'application/pdf',
    'png': 'image/png',
    'jpg': 'image/jpeg',
    'jpeg': 'image/jpeg',
    'gif': 'image/gif',
    'webp': 'image/webp',
}

DEFAULT_EXTENSIONS = (
    'pdf, doc, docx, odt, rtf, txt, epub, xls, xlsx, ods, csv, ppt, pptx, odp, jpg, jpeg, png, gif, webp, tif, tiff, '
    'dwg, dxf, step, stp, stl, igs, ifc, mp3, mp4, zip, 7z, rar'
)
DEFAULT_MAX_SIZE = 50


def get_extension(filename):
    """ Return the extension of a file name in lower case and without the dot. """
    return os.path.splitext(filename or '')[1][1:].lower()


def parse_extensions(text):
    """ Return the extensions that somebody has written in a text, such as "pdf, .DOCX zip". """
    return [extension.lower() for extension in re.findall(r'\w+', text or '')]


def clean_filename(filename):
    """ Return the name without folders nor hidden characters, and with each accent and its letter in one character,
    because macOS sends them in two and other systems show them badly. """
    filename = unicodedata.normalize('NFC', filename or '').replace('\\', '/').rpartition('/')[2]
    return ''.join(char for char in filename if unicodedata.category(char)[0] != 'C').strip()


def split_filename(filename):
    """ Return the title and the version that a file name suggests: "pump_manual_v2.1.pdf" is "Pump manual", "2.1". """
    title = os.path.splitext(filename)[0]
    version = ''
    if match := re.search(r'[\s_-]+(?:v|ver|version|rev)[\s._-]?(\d+(?:\.\d+)*)$', title, re.IGNORECASE):
        title, version = title[:match.start()], match[1]
    if ' ' not in title:
        title = re.sub(r'[_-]+', ' ', title)
    title = ' '.join(title.replace('_', ' ').split())
    return (title[:1].upper() + title[1:]) or filename, version


def format_size(env, size):
    """ Return the size of a file as people write it: 850 KB, 2.4 MB. """
    unit = 'KB'
    value = size / 1024
    for unit in ('KB', 'MB', 'GB'):
        if value < 1000:
            break
        if unit != 'GB':
            value /= 1024
    decimals = '0.#' if value < 10 and unit != 'KB' else '0'
    number = format_decimal(max(value, 1), format=decimals, locale=babel_locale_parse(get_lang(env).code))
    return f'{number} {unit}'
