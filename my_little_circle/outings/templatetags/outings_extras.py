from django import template

from ..models import display_name as _display_name

register = template.Library()


@register.filter
def display_name(user):
    """{{ user|display_name }}: profile display name, else the username."""
    return _display_name(user)


@register.filter
def get_item(mapping, key):
    """{{ dict|get_item:key }} for template lookups with a variable key."""
    try:
        return mapping.get(key)
    except AttributeError:
        return None
