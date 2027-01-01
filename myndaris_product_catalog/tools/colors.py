"""Small color helpers, so that the texts can be read with any company color."""

WHITE = '#FFFFFF'
DARK = '#1F2A2E'


def _rgb(color):
    return [int(color[i:i + 2], 16) for i in (1, 3, 5)]


def mix(color, other, share):
    """``share`` (0 to 1) of ``color`` over ``other``."""
    return '#%02X%02X%02X' % tuple(round(a * share + b * (1 - share)) for a, b in zip(_rgb(color), _rgb(other)))


def _luminance(color):
    channels = [value / 255 for value in _rgb(color)]
    channels = [value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4 for value in channels]
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def contrast(color, other):
    light, dark = sorted((_luminance(color), _luminance(other)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def ink_on(background):
    """Color for a text written over ``background``."""
    return WHITE if contrast(WHITE, background) >= contrast(DARK, background) else DARK


def readable(color, background=WHITE):
    """``color``, as dark as needed to be read over a light background."""
    share = 1.0
    while contrast(mix(color, '#000000', share), background) < 4.5 and share > 0:
        share -= 0.05
    return mix(color, '#000000', max(share, 0))
