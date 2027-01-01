import io

from PIL import Image, ImageOps

from odoo.tools import BinaryBytes

MAX_PHOTO_SIZE = 5 * 1024 * 1024
MAX_PHOTO_PIXELS = 25_000_000
PHOTO_SIDE = 512


def clean_photo(data):
    """ Draw the image again in a small size. Nothing else of the file is kept: neither the place where the photo was
    taken nor anything hidden in it.

    :param bytes data: the file that the visitor has sent
    :return: the value of an image field, or None if it is not a valid image
    """
    try:
        with Image.open(io.BytesIO(data), formats=('JPEG', 'PNG')) as image:
            if image.width * image.height > MAX_PHOTO_PIXELS:
                return None
            is_transparent = 'A' in image.getbands() or 'transparency' in image.info
            mode = 'RGBA' if is_transparent else 'RGB'
            if image.mode in ('1', 'P') or 'transparency' in image.info:
                # These ones cannot be reduced well as they are.
                image = image.convert(mode)
            # It is reduced first, so that a big photo does not fill the memory: the other steps make copies of it.
            image.thumbnail((PHOTO_SIDE, PHOTO_SIDE))
            image = ImageOps.exif_transpose(image).convert(mode)
            clean = Image.new(image.mode, image.size)
            clean.paste(image)
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        return None
    output = io.BytesIO()
    if is_transparent:
        clean.save(output, 'PNG', optimize=True)
    else:
        clean.save(output, 'JPEG', quality=88)
    return BinaryBytes(output.getvalue())
