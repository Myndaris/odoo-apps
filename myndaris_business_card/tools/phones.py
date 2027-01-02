"""Phone numbers as people write them, and as phones dial them."""
import re

PHONE_RE = re.compile(r'\+?[0-9(][0-9\s().\-/]{2,28}')
# +1 555 123 4567 ext. 12
EXTENSION_RE = re.compile(r'[\s,;]*(?:extensi[oó]n|ext\.?|x|#)[\s:.]*([0-9]{1,6})$', re.IGNORECASE)
MIN_DIGITS = 3
# The longest number of the world, with its country code (recommendation E.164 of the ITU).
MAX_DIGITS = 15


def _count_digits(value):
    return len(re.sub(r'\D', '', value))


def _has_two_numbers(value):
    """ Return whether there are two numbers, as in 961234567 / 600123456. """
    # In 030 / 1234567 the bar only separates the area code, that is short.
    area_code = value.rpartition('/')[0]
    if _count_digits(area_code) > (7 if re.match(r'\(?[+0]', value) else 5):
        return True
    return any(
        _count_digits(value[:dash.start()]) >= 6 and _count_digits(value[dash.end():]) >= 6
        for dash in re.finditer(r'\s-\s', value))


def get_dial_number(value):
    """ Return a phone number ready to dial, or False if it is not one. An extension goes after a comma, that is a pause. """
    value = (value or '').strip()
    extension = EXTENSION_RE.search(value)
    if extension:
        value = value[:extension.start()]
    # (+34) 600 000 000
    value = re.sub(r'^\(\s*(\+|00)\s*(\d{1,3})\s*\)', r'\1\2 ', value)
    if not PHONE_RE.fullmatch(value):
        return False
    is_international = value.startswith(('+', '00'))
    # The (0) of numbers such as +44 (0)20 7946 0958 is only for calls inside the country. Italy (39) keeps it.
    if is_international and not re.match(r'(\+|00)\s*39', value):
        value = re.sub(r'\(\s*0\s*\)', '', value)
    digits = re.sub(r'\D', '', value)
    if value.startswith('00'):
        digits = digits[2:]
    if not MIN_DIGITS <= len(digits) <= MAX_DIGITS or _has_two_numbers(value):
        return False
    return ('+' if is_international else '') + digits + (f',{extension[1]}' if extension else '')
