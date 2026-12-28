from django import template
from django.utils.html import format_html

from ...models.relshop import RelShop

register = template.Library()

@register.filter
def displayUpgraded(rel: RelShop, field: str) -> str or 0 or '':
    value = getattr(rel.item, f"get_{field}_display")() or '' if hasattr(rel.item, f"get_{field}_display") else getattr(rel.item, field, None) or 0
    if value in ["-", "0"]: value = 0

    upgrade_value = getattr(rel, field, None)
    if upgrade_value:
        mod = getattr(rel, f"mod_{field}")
        value = f"{value} (+ {upgrade_value})" if mod == "append" else format_html(f"<s>{value}</s> (stattdessen {upgrade_value})")

    return value