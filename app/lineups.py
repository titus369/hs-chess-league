"""Lineups and results: who played on each board of a table, and the scores.

The form is the submitted lineup form (request.form, or any dict-like object
with .get), so this module has no web code and can be tested directly.
"""
from sqlalchemy import func

from . import db
from .forms import to_id, to_int_or_none
from .models import BOARDS, Player, RosterEntry
from .pairings import PairingError, get_round, later_rounds_note

# result code -> (home_score, away_score, home_present, away_present)
# A side that forfeits is stored with a NULL player.
RESULTS = {
    "0F-0F": (0.0, 0.0, False, False),
    "1-0": (1.0, 0.0, True, True),
    "0-1": (0.0, 1.0, True, True),
    "0.5-0.5": (0.5, 0.5, True, True),
    "1F-0F": (1.0, 0.0, True, False),
    "0F-1F": (0.0, 1.0, False, True),
}


def add_pasted_substitute(team, game, side, form):
    """Turn a pasted player who isn't on `team`'s roster into a roster substitute.
    Reuses the school's existing player with that Lichess username if there is one,
    otherwise creates the player. Returns the player id. Raises PairingError if the
    player can't join this team; the caller's rollback undoes anything added here."""
    name = form.get(f"{side}_new_name_{game.id}", "").strip()
    username = form.get(f"{side}_new_username_{game.id}", "").strip()
    raw_rating = form.get(f"{side}_new_rating_{game.id}", "").strip()
    where = f"{side.title()} board {game.board}"
    if not name or not username:
        raise PairingError(f"{where}: a new substitute needs a name and Lichess username.")
    try:
        rating = to_int_or_none(raw_rating)
    except ValueError:
        raise PairingError(f"{where}: rating '{raw_rating}' isn't a number.") from None

    player = Player.query.filter(
        Player.tournament_id == team.tournament_id,
        func.lower(Player.lichess_username) == username.lower(),
    ).first()
    if player is not None:
        if player.school_id != team.school_id:
            raise PairingError(
                f"{where}: Lichess username {username} belongs to {player.name} of {player.school.name}, "
                f"who can't play for {team.name}."
            )
        if any(entry.team_id == team.id for entry in player.roster_entries):
            return player.id
        core_team = player.blocking_core_team(team)
        if core_team:
            raise PairingError(
                f"{where}: {player.name} is core on {core_team.name} and can't join the lower team {team.name}."
            )
    else:
        player = Player(
            tournament_id=team.tournament_id,
            school_id=team.school_id,
            name=name,
            lichess_username=username,
            rating=rating,
        )
        db.session.add(player)

    last_position = max((entry.position for entry in team.roster), default=0.0)
    db.session.add(RosterEntry(team=team, player=player, position=last_position + 1.0, is_core=False))
    db.session.flush()
    return player.id


def save_match_lineup(match, form):
    """Save one table's players and results from the submitted form. Everything is
    checked before anything is written. Raises PairingError for the director."""
    if match.home_team is None or match.away_team is None:
        raise PairingError("Assign both teams before entering player lineups.")
    if len(match.games) != BOARDS:
        raise PairingError(f"A match lineup must have exactly {BOARDS} boards.")

    teams = {"home": match.home_team, "away": match.away_team}
    roster_players = {
        side: {entry.player_id: entry.player for entry in team.roster}
        for side, team in teams.items()
    }

    assignments = []
    scores = []
    for game in match.games:
        result = form.get(f"result_{game.id}", "")
        if result and result not in RESULTS:
            raise PairingError(f"Board {game.board}: choose a valid result.")
        home_score, away_score, home_present, away_present = (
            RESULTS[result] if result else (None, None, None, None)
        )

        for side, present in (("home", home_present), ("away", away_present)):
            team = teams[side]
            raw_player_id = form.get(f"{side}_player_{game.id}", "").strip()
            if raw_player_id == "new" and present is not False:
                player_id = add_pasted_substitute(team, game, side, form)
                roster_players[side][player_id] = db.session.get(Player, player_id)
            elif raw_player_id and not raw_player_id.isdigit() and raw_player_id != "new":
                raise PairingError("Choose a valid roster player for each board.")
            else:
                player_id = int(raw_player_id) if raw_player_id.isdigit() else None

            if present is False:
                # This side forfeited: nobody played for it on this board.
                player_id = None
            elif present and player_id is None:
                raise PairingError(
                    f"Board {game.board}: a {result} result needs a {team.name} player. "
                    f"Use a forfeit result if nobody played."
                )
            if player_id is not None and player_id not in roster_players[side]:
                raise PairingError(
                    f"{side.title()} board {game.board}: choose a player from {team.name}'s roster."
                )
            assignments.append((game, side, player_id))
        scores.append((game, home_score, away_score))

    selected_players = [player_id for _, _, player_id in assignments if player_id is not None]
    if len(selected_players) != len(set(selected_players)):
        raise PairingError("A player can only be assigned to one board in this match.")

    players_in_other_matches = {
        player_id
        for other_match in match.round.matches
        if other_match.id != match.id
        for game in other_match.games
        for player_id in (game.home_player_id, game.away_player_id)
        if player_id is not None
    }
    if players_in_other_matches.intersection(selected_players):
        raise PairingError("A player can only be assigned to one match in a round.")

    for _, side, player_id in assignments:
        if player_id is None:
            continue
        team = teams[side]
        core_team = roster_players[side][player_id].blocking_core_team(team)
        if core_team:
            raise PairingError(
                f"{core_team.name}'s core player cannot play for the lower team {team.name}."
            )

    # Clear every board whose player changes first (with its result): moving players
    # between boards one at a time would briefly list a player twice.
    for game, side, player_id in assignments:
        if getattr(game, f"{side}_player_id") != player_id:
            setattr(game, f"{side}_player_id", None)
            game.home_score = game.away_score = None
    db.session.flush()
    for game, side, player_id in assignments:
        setattr(game, f"{side}_player_id", player_id)
    for game, home_score, away_score in scores:
        game.home_score = home_score
        game.away_score = away_score


def save_lineup(tournament, number, match_id, form):
    """Save the lineup and results of one table in round `number`. Works in any
    round, including rounds before ones already paired (their team pairings stay
    locked; only players and results change). Returns (match, notes)."""
    rd = get_round(tournament, number)
    if rd is None:
        raise PairingError(f"Round {number} hasn't been created yet.")
    match = next((m for m in rd.matches if m.id == to_id(match_id)), None)
    if match is None:
        raise PairingError("That match does not exist in this round.")
    save_match_lineup(match, form)
    note = later_rounds_note(tournament, number)
    return match, [note] if note else []
