import re

COLOR_RE = re.compile(r'#[0-9a-fA-F]{6}')
# Contrast that WCAG 2 asks for in normal texts.
MIN_CONTRAST = 4.5


def _get_channels(color):
    return [int(color[index:index + 2], 16) for index in (1, 3, 5)]


def get_luminance(color):
    """ Return the relative luminance of a #RRGGBB color, as WCAG 2 defines it. """
    channels = [channel / 255 for channel in _get_channels(color)]
    red, green, blue = (
        channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4
        for channel in channels)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def get_contrast(color, other):
    darker, lighter = sorted((get_luminance(color), get_luminance(other)))
    return (lighter + 0.05) / (darker + 0.05)


def mix(color, other, ratio):
    """ Return the color with a part of the other one, from 0 (none of it) to 1 (only the other). """
    return '#%02X%02X%02X' % tuple(
        round(channel * (1 - ratio) + other_channel * ratio)
        for channel, other_channel in zip(_get_channels(color), _get_channels(other)))


def get_ink(background):
    """ Return the text color that is easier to read on this background. """
    white, dark = '#FFFFFF', '#14181F'
    if get_contrast(white, background) >= MIN_CONTRAST:
        return white
    # Pure black only where the softer one is not dark enough.
    return dark if get_contrast(dark, background) >= MIN_CONTRAST else '#000000'


def get_readable(color, *backgrounds, contrast=MIN_CONTRAST):
    """ Return the color, darker or lighter if that is needed to read it on all these backgrounds. """
    target = '#000000' if get_luminance(backgrounds[0]) > 0.18 else '#FFFFFF'
    for step in range(21):
        candidate = mix(color, target, step / 20)
        if all(get_contrast(candidate, background) >= contrast for background in backgrounds):
            return candidate
    return target
