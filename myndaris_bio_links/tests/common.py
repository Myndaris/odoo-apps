import io

from PIL import Image


def make_image(width=600, height=400, color='#2F6B3C'):
    """ Return the bytes of a plain PNG image. """
    stream = io.BytesIO()
    Image.new('RGB', (width, height), color).save(stream, 'PNG')
    return stream.getvalue()
