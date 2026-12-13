"""Team byes, set from the team's page: add, change or remove a bye in any round.

Rules
  * A bye can be full (1 match point), half (0.5) or zero (0), in any round,
    including rounds already played: the director can correct a bye later.
  * A team may have at most MAX_HALF_BYES half-point byes that it requested or
    got for joining late; a further half-point bye is saved as a zero-point bye.
  * A team that is at a table in a round can't also have a bye in it: take it
    off the table on the round page first.
  * A second full-point bye is allowed when set by hand, with a warning (the
    pairing engine never gives one itself).
Team pairings of earlier rounds are never changed here.
"""
from . import db
from .models import MAX_HALF_BYES, Bye, Round
from .pairings import (
    BYE_TYPES,
    PRESET_BYE_SOURCES,
    PairingError,
    get_round,
    half_byes_used,
    later_rounds_note,
    round_has_pairings,
    team_bye,
    team_match,
)
from .standings import load_rounds


def team_bye_rows(tournament, team):
    """One row per round for the team's page: its bye (if any), or the table it
    plays at (then no bye can be set)."""
    rounds_by_number = {rd.number: rd for rd in load_rounds(tournament)}
    rows = []
    for number in range(1, tournament.num_rounds + 1):
        rd = rounds_by_number.get(number)
        bye, match = team_bye(rd, team), team_match(rd, team)
        rows.append({
            "number": number,
            "bye_type": bye.bye_type if bye else "",
            "late_join": bye is not None and bye.source == "late_join",
            "table": match.table_number if match else None,
        })
    return rows


def set_team_bye(tournament, team, number, bye_type):
    """Give `team` a 'full', 'half' or 'zero' bye in round `number`, change its
    bye, or remove it (bye_type ''). Returns notes for the director."""
    if not 1 <= number <= tournament.num_rounds:
        raise PairingError("Choose a valid tournament round.")
    if bye_type not in ("", *BYE_TYPES):
        raise PairingError("Choose a full-point, half-point or zero-point bye.")

    rd = get_round(tournament, number)
    bye = team_bye(rd, team)
    match = team_match(rd, team)
    if match is not None:
        raise PairingError(f"{team.name} plays at table {match.table_number} in round {number}. "
                           f"Take it off that table on the round {number} page before changing its bye.")

    notes = []
    if not bye_type:
        if bye is None:
            raise PairingError(f"{team.name} has no bye in round {number}.")
        db.session.delete(bye)
        db.session.flush()
        notes.append(f"Removed {team.name}'s {bye.bye_type}-point bye for round {number}.")
        if round_has_pairings(rd):
            notes.append(f"{team.name} is not placed in round {number} now; pair it on the round {number} page.")
    else:
        if bye_type == "half" and half_byes_used(tournament, number, team.id) >= MAX_HALF_BYES:
            bye_type = "zero"
            notes.append(f"{team.name} already has {MAX_HALF_BYES} half-point byes, "
                         f"so round {number} was saved as a zero-point bye.")
        if bye_type == "full":
            other_full = [b.round.number for b in Bye.query.filter_by(team_id=team.id, bye_type="full")
                          if b.round.number != number]
            if other_full:
                notes.append(f"Warning: {team.name} already had a full-point bye in round {other_full[0]}.")
        if rd is None:
            rd = Round(tournament_id=tournament.id, number=number)
            db.session.add(rd)
            db.session.flush()
        if bye is None:
            db.session.add(Bye(round=rd, team=team, bye_type=bye_type, source="requested"))
        else:
            bye.bye_type = bye_type
            if bye.source not in PRESET_BYE_SOURCES:
                # A bye the director sets by hand is kept when the round is regenerated.
                bye.source = "requested"
        db.session.flush()
        notes.insert(0, f"Saved a {bye_type}-point bye for {team.name} in round {number}.")

    later = later_rounds_note(tournament, number)
    if later:
        notes.append(later)
    return notes


def byes_by_team(tournament):
    """{team_id: [(round number, bye type), ...]} for every bye in the tournament."""
    byes = {}
    for rd in load_rounds(tournament):
        for bye in rd.byes:
            byes.setdefault(bye.team_id, []).append((rd.number, bye.bye_type))
    return byes
