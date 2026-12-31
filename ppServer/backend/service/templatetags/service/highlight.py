import re

from django import template
from django.utils.html import escape, mark_safe

register = template.Library()


@register.filter
def highlight(value, search_term):
    if not value or not search_term: return value

    escaped_value = escape(str(value))
    escaped_term = escape(str(search_term))

    pattern = re.compile(re.escape(escaped_term))

    highlighted = pattern.sub(lambda match: f"<mark>{match.group(0)}</mark>", escaped_value,)

    return mark_safe(highlighted)