"""The app's pages. Each module covers one area of the tournament; the league
rules they call live outside this package (pairings, lineups, teams, byes,
standings, grand_prix, tournaments)."""
from contextlib import contextmanager

from flask import Blueprint, flash

from .. import db
from ..models import Team, Tournament
from ..pairings import PairingError

bp = Blueprint("main", __name__)


def tournament_or_404(tournament_id):
    """The tournament a page is about. Once directors log in, this is the one
    place that will check the director may see it."""
    return db.get_or_404(Tournament, tournament_id)


def team_or_404(tournament, team_id):
    return Team.query.filter_by(id=team_id, tournament_id=tournament.id).first_or_404()


def flash_all(notes):
    for note in notes:
        flash(note)


@contextmanager
def saving(*errors):
    """Save the changes made inside the block. If it raises one of `errors`
    (PairingError by default), undo them and show the message instead."""
    errors = errors or (PairingError,)
    try:
        yield
        db.session.commit()
    except errors as err:
        db.session.rollback()
        flash(str(err))


from . import rounds, standings, teams, tournaments  # noqa: E402, F401  (registers the pages)
