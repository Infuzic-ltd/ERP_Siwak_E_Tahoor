from django.core.exceptions import ValidationError

MAX_IMAGE_BYTES = 2 * 1024 * 1024


def validate_image_size(file):
    if file.size > MAX_IMAGE_BYTES:
        raise ValidationError("Image is too large; the maximum is 2 MB.")
