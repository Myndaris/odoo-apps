# Words that belong to the surname or name that follows them: Juan de la Cruz, Vincent van Gogh.
PARTICLES = {
    'al', 'bin', 'da', 'das', 'de', 'del', 'della', 'den', 'der', 'di', 'do', 'dos', 'du', 'el', 'ibn', 'la', 'las',
    'le', 'los', 'ten', 'ter', 'van', 'von',
}


def split_name(name):
    """ Return the first name and the surname, as well as they can be guessed from the full name. """
    name = ' '.join((name or '').split())
    if ',' in name:
        last_name, first_name = name.split(',', 1)
        return first_name.strip(), last_name.strip()
    parts, prefix = [], ''
    for word in name.split():
        if parts and word.lower() in PARTICLES:
            prefix += word + ' '
            continue
        parts.append(prefix + word)
        prefix = ''
    if prefix:
        parts.append(prefix.strip())
    # With four words, two are usually the name and two the surname.
    cut = 2 if len(parts) > 3 else 1
    return ' '.join(parts[:cut]), ' '.join(parts[cut:])
