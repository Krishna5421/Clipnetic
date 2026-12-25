from django import template

from apps.shares.constants import format_bytes

register = template.Library()


@register.filter
def cn_filesize(value):
    return format_bytes(value)
