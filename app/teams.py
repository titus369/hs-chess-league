"""Teams and rosters: adding a team, editing its roster, and its round history.

Functions that read a submitted form take it as `form` (request.form, or any
dict-like object with .get and .getlist). User errors raise PairingError, whose
message is shown to the director.
"""
from sqlalchemy import or_

from . import db
from .forms import check_length, check_player, is_number, to_rating
from .models import BOARDS, MAX_HALF_BYES, Bye, Game, Match, Player, RosterEntry, Round, School, Team
from .pairings import PairingError, first_unpaired_round, get_round, late_join_bye_plan, team_bye, team_match
from .standings import load_rounds

NEW_ROSTER_ROWS = 3   # blank rows offered on the Edit team page


def get_or_create_school(name):
    name = " ".join((name or "").split())
    if not name:
        return None
    school = School.query.filter(db.func.lower(School.name) == name.lower()).first()
    if not school:
        school = School(name=name)
        db.session.add(school)
        db.session.flush()
    return school


def check_username_school(tournament_id, school_id, username, where=""):
    """Players of one school may share a Lichess username (one player can be on
    two of its teams), but players of different schools may not."""
    other = Player.query.filter(
        Player.tournament_id == tournament_id,
        db.func.lower(Player.lichess_username) == username.lower(),
        Player.school_id != school_id,
    ).first()
    if other:
        raise PairingError(f'{where}Lichess username "{username}" already belongs to {other.name} '
                           f"of {other.school.name}.")


def team_game_counts(team):
    """How many boards each player has been assigned to for this team (any round)."""
    counts = {}
    games = (
        Game.query.join(Match, Game.match_id == Match.id)
        .filter(or_(Match.home_team_id == team.id, Match.away_team_id == team.id))
        .all()
    )
    for game in games:
        for side in ("home", "away"):
            player_id = getattr(game, f"{side}_player_id")
            if player_id is not None and getattr(game.match, f"{side}_team_id") == team.id:
                counts[player_id] = counts.get(player_id, 0) + 1
    return counts


def school_players_for(team):
    """Every player of the team's school in this tournament, by name."""
    return (
        Player.query.filter_by(tournament_id=team.tournament_id, school_id=team.school_id)
        .order_by(Player.name, Player.id)
        .all()
    )


def add_team(tournament, form):
    """Add a team from the Add team form: school, 4 core players in board order,
    and optional bye requests. A team added after pairing has started joins at the
    first unpaired round and gets byes for the rounds it missed (half-point up to
    the cap, then zero). Returns (team, notes)."""
    school_name = form.get("school", "").strip()
    names = [value.strip() for value in form.getlist("name")]
    lichess_names = [value.strip() for value in form.getlist("lichess_username")]
    raw_ratings = [value.strip() for value in form.getlist("rating")]

    if not school_name:
        raise PairingError("Enter a school name.")

    join_round = first_unpaired_round(tournament)
    if join_round > tournament.num_rounds:
        raise PairingError("Every round has already been paired, so a new team can't join this tournament.")
    late_byes = late_join_bye_plan(join_round)
    late_half = sum(1 for _, bye_type in late_byes if bye_type == "half")

    bye_requests = []
    for round_number in range(join_round, tournament.num_rounds + 1):
        bye_type = form.get(f"bye_round_{round_number}", "")
        if bye_type not in ("", "half", "zero"):
            raise PairingError(f"Invalid bye request for round {round_number}.")
        if bye_type:
            bye_requests.append((round_number, bye_type))
    requested_half = sum(1 for _, bye_type in bye_requests if bye_type == "half")
    if late_half + requested_half > MAX_HALF_BYES:
        if late_half:
            raise PairingError(
                f"This team joins in round {join_round} and already gets {late_half} late-join "
                f"half-point bye{'s' if late_half != 1 else ''}, so it can request at most "
                f"{MAX_HALF_BYES - late_half} more.")
        raise PairingError(f"A team may request at most {MAX_HALF_BYES} half-point byes.")

    if not (len(names) == len(lichess_names) == len(raw_ratings) == BOARDS
            and all(names) and all(lichess_names)):
        raise PairingError(f"Enter a name and Lichess username for all {BOARDS} core players.")
    check_length(school_name, "School name")
    for board, (name, username) in enumerate(zip(names, lichess_names), start=1):
        check_player(name, username, f"Board {board}: ")
    ratings = [to_rating(value) for value in raw_ratings]

    school = get_or_create_school(school_name)
    for board, username in enumerate(lichess_names, start=1):
        check_username_school(tournament.id, school.id, username, f"Board {board}: ")
    existing = [x.team_number for x in tournament.teams if x.school_id == school.id]
    team = Team(tournament=tournament, school=school, team_number=max(existing, default=0) + 1,
                joined_round=join_round)
    db.session.add(team)
    db.session.flush()
    for index in range(BOARDS):
        player = Player(tournament=tournament, school=school, name=names[index],
                        lichess_username=lichess_names[index], rating=ratings[index])
        db.session.add_all([player, RosterEntry(team=team, player=player, position=float(index + 1), is_core=True)])

    for round_number, bye_type, source in (
        [(n, bye_type, "late_join") for n, bye_type in late_byes]
        + [(n, bye_type, "requested") for n, bye_type in bye_requests]
    ):
        rd = get_round(tournament, round_number)
        if rd is None:
            rd = Round(tournament_id=tournament.id, number=round_number)
            db.session.add(rd)
            db.session.flush()
        db.session.add(Bye(round=rd, team=team, bye_type=bye_type, source=source))
    db.session.flush()

    notes = [f"Added {team.name} with {BOARDS} core players."]
    if late_byes:
        zero = len(late_byes) - late_half
        parts = [f"{late_half} half-point"] if late_half else []
        if zero:
            parts.append(f"{zero} zero-point")
        missed = "round 1 was" if join_round == 2 else f"rounds 1 to {join_round - 1} were"
        notes.append(f"{team.name} joins in round {join_round}; {missed} recorded as late-join "
                     f"byes ({' and '.join(parts)}).")
    return team, notes


def remove_roster_player(team, player_id):
    """Take a player who hasn't played for the team off its roster. Returns their name."""
    entry = RosterEntry.query.filter_by(team_id=team.id, player_id=player_id).first()
    if entry is None:
        raise PairingError("That player isn't on this team's roster.")
    name = entry.player.name
    if team_game_counts(team).get(player_id):
        raise PairingError(f"{name} has played for {team.name}, so they can't be removed from its roster.")
    db.session.delete(entry)
    db.session.flush()
    return name


def edit_team_roster(team, form):
    """Save the Edit team form: the team's school and its roster (order, core
    players, names, usernames, ratings, added and removed players). Everything is
    checked before anything changes. Raises PairingError for the director."""
    existing_entries = {f"e_{entry.id}": entry for entry in team.roster}
    new_row_keys = {f"n_{number}" for number in range(1, NEW_ROSTER_ROWS + 1)}
    current_player_ids = {entry.player_id for entry in team.roster}
    school_players = school_players_for(team)
    game_counts = team_game_counts(team)

    school_name = form.get("school", "").strip()
    if not school_name:
        raise PairingError("Enter a school name.")
    check_length(school_name, "School name")
    target_school = School.query.filter(
        db.func.lower(School.name) == school_name.lower()
    ).first()

    row_keys = form.getlist("row")
    allowed_keys = set(existing_entries) | new_row_keys
    if len(row_keys) != len(set(row_keys)) or not set(row_keys) <= allowed_keys:
        raise PairingError("Invalid roster form submission.")

    planned_rows = []

    for key in row_keys:
        is_new = key in new_row_keys
        is_core = form.get(f"{key}_core") == "1"
        remove = form.get(f"{key}_remove") == "1"

        if remove:
            continue

        name = form.get(f"{key}_name", "").strip()
        username = form.get(f"{key}_username", "").strip()
        rating_value = form.get(f"{key}_rating", "").strip()
        raw_player_id = form.get(f"{key}_player_id", "").strip() if is_new else ""

        # An untouched blank row is ignored; partially filled rows are invalid.
        if is_new and not any((name, username, rating_value, is_core, raw_player_id)):
            continue

        if not name or not username:
            if not raw_player_id:
                raise PairingError("Every new player needs a name and Lichess username, or select an existing player.")

        rating = to_rating(rating_value)

        entry = existing_entries.get(key)
        # Check typed names and usernames when they are new or changed, so an old
        # value already saved doesn't block unrelated edits to the team.
        typed_new = is_new and not raw_player_id
        if typed_new or (entry and (name, username) != (entry.player.name, entry.player.lichess_username)):
            check_player(name, username)
        if typed_new or (entry and username.lower() != entry.player.lichess_username.lower()):
            school_id = entry.player.school_id if entry else (target_school.id if target_school else None)
            check_username_school(team.tournament_id, school_id, username)
        player_id = entry.player_id if entry else None
        selected_player_id = None
        selected_player = None
        if is_new:
            if raw_player_id:
                if not is_number(raw_player_id):
                    raise PairingError("Choose a valid existing player.")
                selected_player_id = int(raw_player_id)
                selected_player = next(
                    (player for player in school_players if player.id == selected_player_id),
                    None,
                )
                if (
                    selected_player is None
                    or target_school is None
                    or selected_player.school_id != target_school.id
                    or selected_player_id in current_player_ids
                ):
                    raise PairingError("Choose an existing player from this school's roster who is not already on this team.")
                player_id = selected_player.id

        if player_id is not None:
            player = entry.player if entry else selected_player
            current_core_team = player.core_team
            if current_core_team and current_core_team.id != team.id:
                blocking = target_school and player.blocking_core_team(team, school_id=target_school.id)
                if blocking:
                    raise PairingError(f"{blocking.name}'s core player cannot join the lower team {team.name}.")
                if is_core:
                    raise PairingError("A player already core on another team can only be added as a substitute.")

        planned_rows.append({
            "key": key,
            "entry": entry,
            "is_new": is_new,
            "selected_player_id": selected_player_id,
            "selected_player": selected_player,
            "player_id": player_id,
            "is_core": is_core,
            "name": name,
            "username": username,
            "rating": rating,
        })

    core_count = sum(row["is_core"] for row in planned_rows)
    if core_count != BOARDS:
        raise PairingError(f"A team must have exactly {BOARDS} core players.")
    roster_player_ids = [
        row["player_id"] for row in planned_rows
        if row["player_id"] is not None
    ]
    if len(roster_player_ids) != len(set(roster_player_ids)):
        raise PairingError("A player can only appear once on this team roster.")

    retained_keys = {row["key"] for row in planned_rows}
    for key, entry in existing_entries.items():
        if key in retained_keys:
            continue
        if game_counts.get(entry.player_id):
            raise PairingError(f"{entry.player.name} is already assigned in a {team.name} lineup and cannot be removed.")

    school = get_or_create_school(school_name)
    team.school = school

    # Demote first to release the one-core-team-per-player database constraint.
    for entry in existing_entries.values():
        entry.is_core = False
    db.session.flush()

    for key, entry in existing_entries.items():
        if key not in retained_keys:
            db.session.delete(entry)
    db.session.flush()

    entries_to_update = []
    for position, row in enumerate(planned_rows, start=1):
        entry = row["entry"]

        if row["is_new"]:
            if row["selected_player_id"]:
                player = row["selected_player"]
            else:
                player = Player(
                    tournament_id=team.tournament_id,
                    school=school,
                    name=row["name"],
                    lichess_username=row["username"],
                    rating=row["rating"],
                )
            entry = RosterEntry(
                team=team,
                player=player,
                position=float(position),
                is_core=False,
            )
            db.session.add(entry)
        else:
            entry.player.name = row["name"]
            entry.player.lichess_username = row["username"]
            entry.player.rating = row["rating"]
            entry.position = float(position)

        entries_to_update.append((entry, row["is_core"]))

    db.session.flush()

    for entry, is_core in entries_to_update:
        entry.is_core = is_core

    db.session.flush()


def team_history(tournament, team):
    """One row per round: the team's match (opponent, side, game points) or bye."""
    rounds_by_number = {rd.number: rd for rd in load_rounds(tournament)}
    history = []
    for number in range(1, tournament.num_rounds + 1):
        rd = rounds_by_number.get(number)
        match, bye = team_match(rd, team), team_bye(rd, team)
        row = {"number": number, "match": match, "opponent": None, "is_home": None,
               "team_points": None, "opponent_points": None, "complete": False, "bye": None}
        if match:
            is_home = match.home_team_id == team.id
            row.update(
                opponent=match.away_team if is_home else match.home_team,
                is_home=is_home,
                team_points=match.home_game_points if is_home else match.away_game_points,
                opponent_points=match.away_game_points if is_home else match.home_game_points,
                complete=match.is_complete,
            )
        else:
            row["bye"] = bye
        history.append(row)
    return history
