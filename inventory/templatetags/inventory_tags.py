from django import template
from django.templatetags.static import static

from inventory.models import ItemCategory

register = template.Library()

# Placeholder art until the client's real product photos are uploaded on the item form.
PLACEHOLDERS_BY_KEYWORD = (
    ("stick", "img/stick.svg"),
    ("wrap", "img/wrapper.svg"),
    ("card", "img/card.svg"),
    ("box", "img/box.svg"),
)


@register.filter
def item_image(item):
    if item.image:
        return item.image.url
    if item.category == ItemCategory.FINISHED:
        return static("img/miswak-box.svg")
    name = item.name.lower()
    for keyword, path in PLACEHOLDERS_BY_KEYWORD:
        if keyword in name:
            return static(path)
    return static("img/item.svg")
