from django.db import transaction
from django.utils import timezone

from .models import DocumentSequence


def next_number(company, key, prefix=None, on_date=None, yearly=True, width=4):
    """Return the next document number for ``company``.

    The sequence row is locked with SELECT ... FOR UPDATE so two users saving
    at the same moment can never receive the same number.
    """
    prefix = prefix or key
    year = (on_date or timezone.localdate()).year if yearly else 0
    with transaction.atomic():
        sequence, _ = DocumentSequence.objects.select_for_update().get_or_create(
            company=company, key=key, year=year
        )
        sequence.last_value += 1
        sequence.save(update_fields=["last_value"])
        value = sequence.last_value
    if yearly:
        return f"{prefix}-{year}-{value:0{width}d}"
    return f"{prefix}-{value:0{width}d}"
