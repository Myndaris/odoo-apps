"""Contact files in the vCard 3.0 format, the usual one of phones.

See RFC 2426 (https://www.rfc-editor.org/rfc/rfc2426).
"""
import re

MAX_LINE_BYTES = 75


def escape(value):
    """ Return the text with the characters that have a meaning in a vCard escaped. """
    value = re.sub(r'([\\,;])', r'\\\1', (value or '').strip())
    return re.sub(r'\r\n|\r|\n', r'\\n', value)


def join(*values):
    """ Return a value made of several parts, such as a name or an address. """
    return ';'.join(escape(value) for value in values)


def fold(line):
    """ Cut a long line in pieces of 75 bytes at most, never in the middle of an accented letter. """
    pieces, piece, size = [], '', 0
    for character in line:
        length = len(character.encode())
        if size + length > MAX_LINE_BYTES:
            pieces.append(piece)
            # The space that marks the continuation also counts.
            piece, size = '', 1
        piece += character
        size += length
    pieces.append(piece)
    return '\r\n '.join(pieces)


def build(properties):
    """ Return the content of the file, as bytes, from a list of (name, value already escaped). """
    lines = ['BEGIN:VCARD', 'VERSION:3.0', *(f'{name}:{value}' for name, value in properties if value), 'END:VCARD']
    return ('\r\n'.join(fold(line) for line in lines) + '\r\n').encode()
