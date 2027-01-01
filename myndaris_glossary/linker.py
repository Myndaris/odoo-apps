"""Link the terms of the glossary in the HTML of a page. Only the text that gets a link changes: the rest of the page
is sent exactly as it was."""
import html
import re
import unicodedata

from markupsafe import escape

TAG_RE = re.compile(
    r'''<!--.*?-->|<(?P<closing>/?)(?P<name>[a-zA-Z][^\s/>]*)(?P<attributes>(?:[^>"']|"[^"]*"|'[^']*')*)>''', re.DOTALL)
CLASS_RE = re.compile(r'(?:^|\s)class="([^"]*)"')
ROLE_RE = re.compile(r'(?:^|\s)role="(?:button|heading|link|menuitem|option|tab)"')
WORD_RE = re.compile(r'\w+')

VOID_TAGS = frozenset((
    'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'))
# Elements whose content is not HTML
RAW_TAGS = frozenset(('script', 'style', 'textarea', 'title'))
EXCLUDED_TAGS = frozenset((
    'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'th', 'caption',
    'a', 'button', 'summary', 'nav', 'dialog',
    'form', 'fieldset', 'label', 'select', 'option', 'datalist', 'output',
    'code', 'pre', 'kbd', 'samp', 'var',
    'audio', 'canvas', 'iframe', 'math', 'noscript', 'object', 'svg', 'template', 'video',
))
# Texts that look like a heading or a button, texts that are hidden when the page opens, and what other apps draw
EXCLUDED_CLASS_RE = re.compile(
    r'(?:^|\s)(?:h[1-6](?:-fs)?|display-[1-6](?:-fs)?|btn|badge|nav-link|modal|offcanvas|dropdown-menu|d-none|'
    r'visually-hidden|o_not_editable|o_snippet_invisible|o_conditional_hidden|o_myndaris_glossary_off)(?=\s|$)')

# Words of up to this length in capital letters are acronyms: "IT" must not be found in "it"
MAX_ACRONYM = 6
QUOTES = str.maketrans("’‘ʼ‐‑\xa0", "'''-- ")
SPACES_RE = re.compile(r'\s+')
# "e-mail", "#vat", "info@vat", "www.vat", "example.com/vat"
NOT_BEFORE_RE = re.compile(r'(?:[-#]|\S*(?:@|://|www\.|\w\.\w)\S*|\w\.)$')
# "vat@example.com", "vat.com"
NOT_AFTER_RE = re.compile(r'@|\.\w')


def _clean(separator):
    return SPACES_RE.sub(' ', separator.translate(QUOTES))


def build_index(phrases):
    """ Return the phrases by their first word, so that the words of a page are only compared with a few of them.

    :param phrases: pairs of a text and the key of its term. The first ones win when a text is repeated.
    """
    index = {}
    for text, key in phrases:
        text = ' '.join(text.split())
        words = WORD_RE.findall(text)
        if not words or len(text) < 2:
            continue
        separators = [_clean(separator) for separator in WORD_RE.split(text)]
        is_acronym = text.isupper() and len(text) <= MAX_ACRONYM
        if not is_acronym:
            words = [word.casefold() for word in words]
        index.setdefault(words[0].casefold(), []).append(
            (words, separators[1:-1], separators[0], separators[-1], is_acronym, key))
    for candidates in index.values():
        candidates.sort(key=lambda candidate: -len(candidate[0]))  # "Value added tax" before "value"
    return index


class TermLinker:

    def __init__(self, index, get_link, linked=(), limit=0):
        """
        :param dict index: result of build_index
        :param get_link: function that receives the key of a term and a text, and returns the HTML of the link
        :param linked: keys of the terms that must not be linked in this page
        :param int limit: maximum number of links, or 0
        """
        self.index = index
        self.get_link = get_link
        self.linked = set(linked)
        self.remaining = limit or -1

    def link_page(self, page, class_name=None):
        """ Link the first appearance of each term in the content of the page (the element "wrap" of Odoo).

        :param str class_name: only inside the elements of this class
        """
        start = page.rfind('<', 0, max(page.find('id="wrap"'), 0))
        opening = TAG_RE.match(page, start) if start >= 0 else None
        if not opening:
            return page
        # Elements that are open now: name of the tag and how many of them are nested
        content = [opening['name'].lower(), 1]
        region = None if class_name else list(content)
        excluded = None
        pieces, copied, position = [], 0, opening.end()
        while content[1] and self.remaining:
            tag = TAG_RE.search(page, position)
            if not tag:
                break
            if region and not excluded and tag.start() > position:
                text = self._link_text(page[position:tag.start()])
                if text is not None:
                    pieces += [page[copied:position], text]
                    copied = tag.start()
            position = tag.end()
            name = (tag['name'] or '').lower()
            if not name or name in VOID_TAGS:
                continue
            if not tag['closing'] and name in RAW_TAGS:
                end = page.find(f'</{name}', position)
                position = end if end >= 0 else len(page)
            change = -1 if tag['closing'] else 1
            for element in (content, region, excluded):
                if element and element[0] == name:
                    element[1] += change
            if excluded and not excluded[1]:
                excluded = None
            if region and not region[1]:
                region = None
            if tag['closing']:
                continue
            if region:
                if not excluded and self._is_excluded(name, tag['attributes']):
                    excluded = [name, 1]
            elif self._has_class(tag['attributes'], class_name):
                region = [name, 1]
        return ''.join([*pieces, page[copied:]]) if pieces else page

    def _has_class(self, attributes, class_name):
        classes = CLASS_RE.search(attributes)
        return bool(classes) and class_name in classes[1].split()

    def _is_excluded(self, name, attributes):
        if name in EXCLUDED_TAGS:
            return True
        classes = CLASS_RE.search(attributes)
        return bool(
            classes and EXCLUDED_CLASS_RE.search(classes[1])
            or ROLE_RE.search(attributes) or 'aria-hidden="true"' in attributes)

    def _link_text(self, source):
        """ Return the text with its links, or None if there are none. """
        text = html.unescape(source) if '&' in source else source
        words = list(WORD_RE.finditer(text))
        pieces, copied, position = [], 0, 0
        while position < len(words) and self.remaining:
            found = self._find_phrase(text, words, position)
            if not found:
                position += 1
                continue
            key, size, start, end = found
            position += size
            if key in self.linked:
                continue
            self.linked.add(key)
            self.remaining -= 1
            pieces += [escape(text[copied:start]), self.get_link(key, text[start:end])]
            copied = end
        return ''.join([*pieces, escape(text[copied:])]) if pieces else None

    def _find_phrase(self, text, words, position):
        """ Return the key of the longest phrase that starts in this word, its number of words, its start and its end. """
        for phrase, separators, before, after, is_acronym, key in self.index.get(words[position][0].casefold(), ()):
            found = words[position:position + len(phrase)]
            if phrase != [word[0] if is_acronym else word[0].casefold() for word in found]:
                continue
            start, end = found[0].start() - len(before), found[-1].end() + len(after)
            if (
                start >= 0
                and separators == [_clean(text[word.end():following.start()]) for word, following in zip(found, found[1:])]
                and _clean(text[start:found[0].start()]) == before
                and _clean(text[found[-1].end():end]) == after
                and self._is_whole_word(text, start, end)
            ):
                return key, len(phrase), start, end
        return None

    def _is_whole_word(self, text, start, end):
        around = text[max(start - 1, 0):start] + text[end:end + 1]
        if any(char.isalnum() or unicodedata.category(char)[0] == 'M' for char in around):
            return False
        return not NOT_BEFORE_RE.search(text[max(start - 100, 0):start]) and not NOT_AFTER_RE.match(text, end)
