"""Reading values typed into forms. Bad input raises ValueError or PairingError,
whose message is shown to the director."""
import re

from .pairings import PairingError

MAX_RATING = 3500
MAX_NAME = 120              # player and school names
MAX_TOURNAMENT_NAME = 160
MAX_ROUNDS = 30
# Lichess's own rule for usernames: 2 to 30 letters, numbers, _ or -.
LICHESS_USERNAME = re.compile(r"[A-Za-z0-9_-]{2,30}")


def is_number(value):
    """True for plain digits 0-9 only (not ² or other Unicode digits)."""
    return value.isascii() and value.isdigit()


def to_id(value):
    """A database id from a form field, or None if the field is empty or not a number."""
    value = str(value or "").strip()
    return int(value) if is_number(value) else None


def to_int_or_none(value):
    """A whole number, or None for an empty field. Raises ValueError otherwise."""
    value = (value or "").strip()
    if not value:
        return None
    if not is_number(value):
        raise ValueError(value)
    return int(value)


def to_rating(value, where=""):
    """A rating from 0 to MAX_RATING, or None for an empty field. `where` starts
    the message (e.g. "Home board 2: ")."""
    try:
        rating = to_int_or_none(value)
    except ValueError:
        rating = MAX_RATING + 1
    if rating is not None and rating > MAX_RATING:
        raise PairingError(f"{where}Ratings must be whole numbers from 0 to {MAX_RATING}, or left blank.")
    return rating


def to_table_count(value, max_tables):
    value = (value or "").strip()
    if not is_number(value) or int(value) < 1:
        raise PairingError("Enter a table count of at least 1.")
    if int(value) > max_tables:
        raise PairingError(f"Enter at most {max_tables} tables (one per team in the tournament).")
    return int(value)


def check_length(value, label, limit=MAX_NAME):
    if len(value) > limit:
        raise PairingError(f"{label} is too long: use at most {limit} characters.")


def check_player(name, username, where=""):
    """A typed player's name and Lichess username."""
    check_length(name, f"{where}Player name")
    if not LICHESS_USERNAME.fullmatch(username):
        raise PairingError(f'{where}Lichess username "{username[:40]}" isn\'t valid. Lichess usernames are '
                           f"2 to 30 letters, numbers, _ or -.")
