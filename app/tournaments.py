"""Tournaments: creating one, its settings, and where it stands."""
from . import db
from .forms import MAX_ROUNDS, MAX_TOURNAMENT_NAME, check_length, to_id
from .models import Round, Tournament
from .pairings import PairingError, round_has_pairings
from .standings import load_rounds


def _checked_settings(name, num_rounds):
    name = (name or "").strip()
    num_rounds = to_id(num_rounds) or 0
    if not name:
        raise PairingError("Give the tournament a name.")
    check_length(name, "Tournament name", MAX_TOURNAMENT_NAME)
    if not 1 <= num_rounds <= MAX_ROUNDS:
        raise PairingError(f"Rounds must be from 1 to {MAX_ROUNDS}.")
    return name, num_rounds


def create_tournament(name, num_rounds):
    name, num_rounds = _checked_settings(name, num_rounds)
    tournament = Tournament(name=name, num_rounds=num_rounds)
    db.session.add(tournament)
    db.session.flush()
    return tournament


def last_used_round(tournament):
    """The highest round with tables or byes in it (0 if none)."""
    return max((rd.number for rd in tournament.rounds if rd.matches or rd.byes), default=0)


def update_settings(tournament, name, num_rounds):
    """Change the name and number of rounds. Rounds can always be added; they can
    only be taken away down to the last round that has tables or byes."""
    name, num_rounds = _checked_settings(name, num_rounds)
    used = last_used_round(tournament)
    if num_rounds < used:
        raise PairingError(f"Round {used} already has tables or byes, so the tournament needs at least "
                           f"{used} rounds. Clear round {used} first to use fewer.")
    for rd in Round.query.filter(Round.tournament_id == tournament.id, Round.number > num_rounds):
        db.session.delete(rd)   # empty rounds only, by the check above
    tournament.name, tournament.num_rounds = name, num_rounds
    db.session.flush()


def current_round_number(tournament):
    """The first round that isn't finished (every table scored). Rounds before it are complete."""
    rounds_by_number = {rd.number: rd for rd in load_rounds(tournament)}
    for number in range(1, tournament.num_rounds + 1):
        rd = rounds_by_number.get(number)
        if rd is None or not rd.is_complete:
            return number
    return tournament.num_rounds + 1


def pairings_round_number(tournament):
    """The round the Pairings button opens: the latest round that has been paired,
    which is the round being played or, if it is finished, the most recent
    completed round. Round 1 if nothing has been paired yet."""
    paired = [rd.number for rd in load_rounds(tournament) if round_has_pairings(rd)]
    return min(max(paired, default=1), tournament.num_rounds)
