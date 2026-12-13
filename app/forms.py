"""Reading values typed into forms. Bad input raises ValueError or PairingError,
whose message is shown to the director."""
from .pairings import PairingError


def to_id(value):
    """A database id from a form field, or None if the field is empty or not a number."""
    value = str(value or "").strip()
    return int(value) if value.isdigit() else None


def to_int_or_none(value):
    """A whole number, or None for an empty field. Raises ValueError otherwise."""
    value = (value or "").strip()
    if not value:
        return None
    if not value.isdigit():
        raise ValueError(value)
    return int(value)


def to_table_count(value):
    value = (value or "").strip()
    if not value.isdigit() or int(value) < 1:
        raise PairingError("Enter a table count of at least 1.")
    return int(value)
