import re
import unicodedata

NUMBERS = '0-9'
ALPHABET = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'


def normalize(text):
    """ Return the text in lower case and without accents, to search and sort. """
    decomposed = unicodedata.normalize('NFKD', text or '').casefold()
    return ' '.join(''.join(char for char in decomposed if not unicodedata.combining(char)).split())


def get_letter(name):
    """ Return the letter of the index where a term goes: "Índice" goes in I, and "¿Qué…?" in Q. """
    char = next((char for char in unicodedata.normalize('NFC', name or '') if char.isalnum()), '0')
    if char.isdigit():
        return NUMBERS
    if char in 'ñÑ':
        return 'Ñ'
    base = unicodedata.normalize('NFD', char)[0]
    return base.upper() if base.isascii() else char.upper()[:1]


def get_sort_key(name):
    letter = get_letter(name)
    return (letter != NUMBERS, 'N~' if letter == 'Ñ' else letter, normalize(name), name)


def get_alphabet(letters):
    """ Return the letters of the index: the whole A-Z if one of them is used, and the others that are used. """
    alphabet = set(letters)
    if alphabet & set(ALPHABET):
        alphabet |= set(ALPHABET)
    return sorted(alphabet, key=lambda letter: get_sort_key(letter if letter != NUMBERS else '0')[:2])


def split_list(text):
    """ Return the texts of a list written by a person: "VAT, V.A.T.; sales tax". """
    return list(dict.fromkeys(filter(None, (' '.join(part.split()) for part in re.split(r'[,;|\n]', text or '')))))
