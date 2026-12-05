from datetime import date

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from sqlalchemy import func, or_

from . import db
from .grand_prix import (
    KICKOFF_PRIZES,
    KINDS,
    TEAM_BONUS,
    WEEKLY_PRIZES,
    GrandPrixError,
    add_arena,
    grand_prix_standings,
    remove_arena,
)
from .models import BOARDS, MAX_HALF_BYES, Bye, Game, Match, Player, RosterEntry, Round, School, Team, Tournament
from .pairings import (
    PRESET_BYE_SOURCES,
    PairingError,
    add_match,
    apply_generated_pairings,
    clear_round,
    create_round,
    first_unpaired_round,
    get_round,
    late_join_bye_plan,
    previous_round_problem,
    require_round_unlocked,
    resize_round,
    round_byes,
    round_has_pairings,
    round_lock_problem,
    round_pairings,
    set_round_pairings,
    team_labels,
)
from .rosters import roster_report, seeded_teams
from .standings import board_standings, team_standings, wallchart

bp = Blueprint("main", __name__)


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


def current_round_number(t):
    """The first round that isn't finished (every table scored). Rounds before it are complete."""
    rounds_by_number = {rd.number: rd for rd in t.rounds}
    for number in range(1, t.num_rounds + 1):
        rd = rounds_by_number.get(number)
        if rd is None or not rd.is_complete:
            return number
    return t.num_rounds + 1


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


@bp.get("/")
def index():
    tournaments = Tournament.query.order_by(Tournament.created_at.desc()).all()
    return render_template("index.html", tournaments=tournaments)

@bp.route("/tournaments/new", methods=["GET", "POST"])
def tournament_new():
    if request.method == "POST":
        name = request.form.get("name", ""). strip()
        try:
            num_rounds = int(request.form.get("num_rounds", 7))
        except ValueError:
            num_rounds = 0
        if not name:
            flash("Give the tournament a name.")
        elif num_rounds < 1:
            flash("Rounds must be at least 1.")
        else:
            t = Tournament(name=name, num_rounds = num_rounds)
            db.session.add(t)
            db.session.commit()
            return redirect(url_for("main.tournament", tournament_id = t.id))
    return render_template("tournament_new.html")

@bp.get("/tournaments/<int:tournament_id>")
def tournament(tournament_id):
    t = db.get_or_404(Tournament, tournament_id)
    join_round = first_unpaired_round(t)
    late_byes = late_join_bye_plan(join_round)
    sort = "tiebreaks" if request.args.get("sort") == "tiebreaks" else "rating"
    return render_template(
        "tournament.html",
        sort = sort,
        t = t,
        standings = wallchart(t, sort),
        schools = School.query.order_by(School.name).all(),
        join_round = join_round,
        late_byes = late_byes,
        max_half_byes = MAX_HALF_BYES,
        half_byes_left = MAX_HALF_BYES - sum(1 for _, bye_type in late_byes if bye_type == "half"),
    )

@bp.get("/tournaments/<int:tournament_id>/teams/<int:team_id>/roster")
def team_roster(tournament_id, team_id):
    t = db.get_or_404(Tournament, tournament_id)
    team = Team.query.filter_by(id=team_id, tournament_id=t.id).first_or_404()
    roster = next(
        roster for roster in roster_report(t.id)
        if roster.team_id == team.id
    )
    rounds_by_number = {rd.number: rd for rd in t.rounds}
    current = current_round_number(t)
    bye_rounds = []
    for number in range(1, t.num_rounds + 1):
        rd = rounds_by_number.get(number)
        bye = next(
            (bye for bye in rd.byes if bye.team_id == team.id),
            None,
        ) if rd else None
        late_join = bye is not None and bye.source == "late_join"
        bye_rounds.append({
            "number": number,
            "bye_type": bye.bye_type if bye else "",
            "late_join": late_join,
            "editable": not late_join and not round_has_pairings(rd),
            "removable": bye is not None and not late_join and number >= current,
        })
    return render_template(
        "team_roster.html",
        t=t,
        team=team,
        roster=roster,
        bye_rounds=bye_rounds,
        game_counts=team_game_counts(team),
    )


@bp.post("/tournaments/<int:tournament_id>/teams/<int:team_id>/roster/<int:player_id>/remove")
def remove_roster_player(tournament_id, team_id, player_id):
    t = db.get_or_404(Tournament, tournament_id)
    team = Team.query.filter_by(id=team_id, tournament_id=t.id).first_or_404()
    entry = RosterEntry.query.filter_by(team_id=team.id, player_id=player_id).first_or_404()
    name = entry.player.name
    if team_game_counts(team).get(player_id):
        flash(f"{name} has played for {team.name}, so they can't be removed from its roster.")
    else:
        db.session.delete(entry)
        db.session.commit()
        flash(f"Removed {name} from {team.name}'s roster.")
    return redirect(url_for("main.team_roster", tournament_id=t.id, team_id=team.id))


@bp.post("/tournaments/<int:tournament_id>/teams/<int:team_id>/roster/byes")
def update_team_bye(tournament_id, team_id):
    t = db.get_or_404(Tournament, tournament_id)
    team = Team.query.filter_by(id=team_id, tournament_id=t.id).first_or_404()
    raw_number = request.form.get("round_number", "").strip()
    bye_type = request.form.get("bye_type", "")
    if not raw_number.isdigit() or not 1 <= int(raw_number) <= t.num_rounds:
        flash("Choose a valid tournament round.")
        return redirect(url_for(
            "main.team_roster",
            tournament_id=t.id,
            team_id=team.id,
        ))
    number = int(raw_number)
    if bye_type not in ("", "half", "zero"):
        flash("Choose a half-point or zero-point bye.")
        return redirect(url_for(
            "main.team_roster",
            tournament_id=t.id,
            team_id=team.id,
        ))

    rd = Round.query.filter_by(tournament_id=t.id, number=number).first()
    bye = next(
        (existing_bye for existing_bye in rd.byes if existing_bye.team_id == team.id),
        None,
    ) if rd else None

    lock = round_lock_problem(t, number)
    if lock:
        flash(lock)
        return redirect(url_for("main.team_roster", tournament_id=t.id, team_id=team.id))
    if bye is not None and bye.source == "late_join":
        flash(f"{team.name} joined late; its round {number} bye is fixed and can't be changed here.")
        return redirect(url_for("main.team_roster", tournament_id=t.id, team_id=team.id))

    if not bye_type:
        if bye is None:
            flash(f"{team.name} has no bye in round {number}.")
        elif number < current_round_number(t):
            flash(f"Round {number} is complete; change its byes on the round {number} page.")
        else:
            paired = round_has_pairings(rd)
            db.session.delete(bye)
            db.session.commit()
            flash(f"Removed {team.name}'s {bye.bye_type}-point bye for round {number}.")
            if paired:
                flash(f"{team.name} is not placed in round {number} now; pair it on the round {number} page.")
        return redirect(url_for(
            "main.team_roster",
            tournament_id=t.id,
            team_id=team.id,
        ))

    if round_has_pairings(rd):
        flash(f"Round {number} has already been paired; its bye request can no longer be changed here.")
        return redirect(url_for(
            "main.team_roster",
            tournament_id=t.id,
            team_id=team.id,
        ))

    if bye and bye.source != "requested":
        flash(f"{team.name}'s bye for round {number} was assigned during pairing and cannot be changed here.")
        return redirect(url_for(
            "main.team_roster",
            tournament_id=t.id,
            team_id=team.id,
        ))

    if bye_type == "half":
        half_byes_used = (
            Bye.query.join(Round, Bye.round_id == Round.id)
            .filter(
                Round.tournament_id == t.id,
                Round.number != number,
                Bye.team_id == team.id,
                Bye.bye_type == "half",
                Bye.source.in_(PRESET_BYE_SOURCES),
            )
            .count()
        )
        if half_byes_used >= MAX_HALF_BYES:
            bye_type = "zero"
            flash(
                f"{team.name} already has {MAX_HALF_BYES} half-point byes; "
                f"a zero-point bye was requested for round {number} instead."
            )

    if rd is None:
        rd = Round(tournament_id=t.id, number=number)
        db.session.add(rd)
        db.session.flush()
    if bye:
        bye.bye_type = bye_type
    else:
        db.session.add(Bye(
            round=rd,
            team=team,
            bye_type=bye_type,
            source="requested",
        ))
    db.session.commit()
    flash(f"Saved {bye_type}-point bye request for {team.name} in round {number}.")
    return redirect(url_for(
        "main.team_roster",
        tournament_id=t.id,
        team_id=team.id,
    ))

@bp.get("/tournaments/<int:tournament_id>/teams/<int:team_id>/history")
def team_history(tournament_id, team_id):
    t = db.get_or_404(Tournament, tournament_id)
    team = Team.query.filter_by(id=team_id, tournament_id=t.id).first_or_404()
    rounds_by_number = {rd.number: rd for rd in t.rounds}
    history = []

    for number in range(1, t.num_rounds + 1):
        rd = rounds_by_number.get(number)
        match = next(
            (
                match for match in rd.matches
                if team.id in (match.home_team_id, match.away_team_id)
            ),
            None,
        ) if rd else None
        bye = next(
            (bye for bye in rd.byes if bye.team_id == team.id),
            None,
        ) if rd else None

        if match:
            is_home = match.home_team_id == team.id
            opponent = match.away_team if is_home else match.home_team
            team_points = match.home_game_points if is_home else match.away_game_points
            opponent_points = match.away_game_points if is_home else match.home_game_points
            history.append({
                "number": number,
                "match": match,
                "opponent": opponent,
                "is_home": is_home,
                "team_points": team_points,
                "opponent_points": opponent_points,
                "complete": match.is_complete,
                "bye": None,
            })
        else:
            history.append({
                "number": number,
                "match": None,
                "opponent": None,
                "is_home": None,
                "team_points": None,
                "opponent_points": None,
                "complete": False,
                "bye": bye,
            })

    return render_template("team_history.html", t=t, team=team, history=history)

def to_int_or_none(value):
    value = (value or "").strip()
    if not value:
        return None
    if not value.isdigit():
        raise ValueError(value)
    return int(value)

@bp.post("/tournaments/<int:tournament_id>/teams")
def add_team(tournament_id):
    t = db.get_or_404(Tournament, tournament_id)
    back = redirect(url_for("main.tournament", tournament_id=t.id))

    school = request.form.get("school","").strip()
    names = [value.strip() for value in request.form.getlist("name")]
    lichess_names = [value.strip() for value in request.form.getlist("lichess_username")]
    ratings = [value.strip() for value in request.form.getlist("rating")]

    if not school:
        flash("Enter a school name.")
        return back

    # A team added after pairing has started joins at the first unpaired round
    # and gets byes for the rounds it missed (half-point up to the cap, then zero).
    join_round = first_unpaired_round(t)
    if join_round > t.num_rounds:
        flash("Every round has already been paired, so a new team can't join this tournament.")
        return back
    late_byes = late_join_bye_plan(join_round)
    half_bye_count = sum(1 for _, bye_type in late_byes if bye_type == "half")

    bye_requests = []
    for round_number in range(join_round, t.num_rounds + 1):
        bye_type = request.form.get(f"bye_round_{round_number}", "")
        if bye_type not in ("", "half", "zero"):
            flash(f"Invalid bye request for round {round_number}.")
            return back
        if bye_type:
            bye_requests.append((round_number, bye_type))
        if bye_type == "half":
            half_bye_count += 1
    if half_bye_count > MAX_HALF_BYES:
        late_half = sum(1 for _, bye_type in late_byes if bye_type == "half")
        if late_half:
            flash(f"This team joins in round {join_round} and already gets {late_half} late-join "
                  f"half-point bye{'s' if late_half != 1 else ''}, so it can request at most "
                  f"{MAX_HALF_BYES - late_half} more.")
        else:
            flash(f"A team may request at most {MAX_HALF_BYES} half-point byes.")
        return back

    if not (len(names) == BOARDS
        and len(lichess_names) == BOARDS
        and len(ratings) == BOARDS
        and all(names)
        and all(lichess_names)):
        flash("Enter a name and Lichess username for all 4 core players.")
        return back

    try:
        ratings = [to_int_or_none(v) for v in request.form.getlist("rating")]
    except ValueError:
        flash("Ratings must be numbers, or left blank.")
        return back
    if len(ratings) != BOARDS:
        flash("Enter a rating for each core player, or leave it blank.")
        return back

    try:
        school = get_or_create_school(school)
        existing = [x.team_number for x in t.teams if x.school_id == school.id]
        team = Team(tournament = t, school = school, team_number=max(existing, default=0) + 1, joined_round=join_round)
        db.session.add(team)
        db.session.flush()

        for index in range(BOARDS):
            player = Player(
                tournament=t,
                school=school,
                name=names[index],
                lichess_username=lichess_names[index],
                rating=ratings[index]
            )
            entry = RosterEntry(
                team=team,
                player=player,
                position=float(index + 1),
                is_core=True
            )
            db.session.add_all([player, entry])

        all_byes = (
            [(n, bye_type, "late_join") for n, bye_type in late_byes]
            + [(n, bye_type, "requested") for n, bye_type in bye_requests]
        )
        for round_number, bye_type, source in all_byes:
            rd = Round.query.filter_by(
                tournament_id=t.id,
                number=round_number,
            ).first()
            if rd is None:
                rd = Round(tournament_id=t.id, number=round_number)
                db.session.add(rd)
                db.session.flush()
            db.session.add(Bye(
                round=rd,
                team=team,
                bye_type=bye_type,
                source=source,
            ))
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise

    flash(f"Added {team.name} with {BOARDS} core players.")
    if late_byes:
        half = sum(1 for _, bye_type in late_byes if bye_type == "half")
        zero = len(late_byes) - half
        parts = [f"{half} half-point"] if half else []
        if zero:
            parts.append(f"{zero} zero-point")
        missed = "round 1 was" if join_round == 2 else f"rounds 1 to {join_round - 1} were"
        flash(f"{team.name} joins in round {join_round}; {missed} recorded as late-join "
              f"byes ({' and '.join(parts)}).")
    return back

@bp.route(
    "/tournaments/<int:tournament_id>/teams/<int:team_id>/edit",
    methods=["GET", "POST"],
)
def edit_team(tournament_id, team_id):
    tournament = db.get_or_404(Tournament, tournament_id)
    team = Team.query.filter_by(
        id=team_id,
        tournament_id=tournament.id,
    ).first_or_404()

    existing_entries = {
        f"e_{entry.id}": entry
        for entry in team.roster
    }
    new_row_keys = {f"n_{number}" for number in range(1, 4)}
    current_player_ids = {entry.player_id for entry in team.roster}
    school_players = (
        Player.query.filter_by(tournament_id=tournament.id, school_id=team.school_id)
        .order_by(Player.name, Player.id)
        .all()
    )

    game_counts = team_game_counts(team)

    if request.method == "POST":
        def return_to_edit():
            return redirect(url_for(
                "main.edit_team",
                tournament_id=tournament.id,
                team_id=team.id,
            ))

        school_name = request.form.get("school", "").strip()
        if not school_name:
            flash("Enter a school name.")
            return return_to_edit()
        target_school = School.query.filter(
            db.func.lower(School.name) == school_name.lower()
        ).first()

        row_keys = request.form.getlist("row")
        allowed_keys = set(existing_entries) | new_row_keys
        if len(row_keys) != len(set(row_keys)) or not set(row_keys) <= allowed_keys:
            flash("Invalid roster form submission.")
            return return_to_edit()

        planned_rows = []

        for key in row_keys:
            is_new = key in new_row_keys
            is_core = request.form.get(f"{key}_core") == "1"
            remove = request.form.get(f"{key}_remove") == "1"

            if remove:
                continue

            name = request.form.get(f"{key}_name", "").strip()
            username = request.form.get(f"{key}_username", "").strip()
            rating_value = request.form.get(f"{key}_rating", "").strip()
            raw_player_id = request.form.get(f"{key}_player_id", "").strip() if is_new else ""

            # An untouched blank row is ignored; partially filled rows are invalid.
            if is_new and not any((name, username, rating_value, is_core, raw_player_id)):
                continue

            if not name or not username:
                if not raw_player_id:
                    flash("Every new player needs a name and Lichess username, or select an existing player.")
                    return return_to_edit()

            try:
                rating = to_int_or_none(rating_value)
            except ValueError:
                flash("Ratings must be numbers, or left blank.")
                return return_to_edit()

            entry = existing_entries.get(key)
            player_id = entry.player_id if entry else None
            selected_player_id = None
            selected_player = None
            if is_new:
                if raw_player_id:
                    if not raw_player_id.isdigit():
                        flash("Choose a valid existing player.")
                        return return_to_edit()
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
                        flash("Choose an existing player from this school's roster who is not already on this team.")
                        return return_to_edit()
                    player_id = selected_player.id

            if player_id is not None:
                player = entry.player if entry else selected_player
                current_core_team = player.core_team
                if current_core_team and current_core_team.id != team.id:
                    blocking = target_school and player.blocking_core_team(team, school_id=target_school.id)
                    if blocking:
                        flash(f"{blocking.name}'s core player cannot join the lower team {team.name}.")
                        return return_to_edit()
                    if is_core:
                        flash("A player already core on another team can only be added as a substitute.")
                        return return_to_edit()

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
            flash(f"A team must have exactly {BOARDS} core players.")
            return return_to_edit()
        roster_player_ids = [
            row["player_id"] for row in planned_rows
            if row["player_id"] is not None
        ]
        if len(roster_player_ids) != len(set(roster_player_ids)):
            flash("A player can only appear once on this team roster.")
            return return_to_edit()

        retained_keys = {row["key"] for row in planned_rows}
        for key, entry in existing_entries.items():
            if key in retained_keys:
                continue
            if game_counts.get(entry.player_id):
                flash(f"{entry.player.name} is already assigned in a {team.name} lineup and cannot be removed.")
                return return_to_edit()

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
                        tournament=tournament,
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

        db.session.commit()
        flash("Team and roster updated.")
        return redirect(url_for(
            "main.team_roster",
            tournament_id=tournament.id,
            team_id=team.id,
        ))

    return render_template(
        "edit_team.html",
        team=team,
        entries=team.roster,
        new_rows=range(1, 4),
        game_counts=game_counts,
        school_players=[
            player for player in school_players
            if player.id not in current_player_ids
            and player.blocking_core_team(team) is None
        ],
    )

@bp.get("/tournaments/<int:tournament_id>/boards")
def boards(tournament_id):
    t = db.get_or_404(Tournament, tournament_id)
    return render_template("boards.html", t=t, by_board=board_standings(t))

@bp.route("/tournaments/<int:tournament_id>/grand-prix", methods=["GET", "POST"])
def grand_prix(tournament_id):
    t = db.get_or_404(Tournament, tournament_id)
    if request.method == "POST":
        action = request.form.get("action")
        try:
            if action == "add":
                raw_date = request.form.get("event_date", "").strip()
                try:
                    event_date = date.fromisoformat(raw_date) if raw_date else None
                except ValueError:
                    raise GrandPrixError(f"'{raw_date}' isn't a date.") from None
                event, created = add_arena(t, request.form.get("arena_id"), request.form.get("kind"), event_date)
                db.session.commit()
                players = len(event.results)
                verb = "added" if created else "re-imported; its earlier results were replaced"
                flash(f"Arena {event.arena_id} ({event.label}) {verb}. {players} players took part.")
            elif action == "remove":
                event = remove_arena(t, request.form.get("event_id", type=int))
                db.session.commit()
                flash(f"Arena {event.arena_id} ({event.label}) removed from the grand prix.")
            else:
                raise GrandPrixError("Unknown grand prix action.")
        except GrandPrixError as err:
            db.session.rollback()
            flash(str(err))
        return redirect(url_for("main.grand_prix", tournament_id=t.id))

    events, rows = grand_prix_standings(t)
    return render_template("grand_prix.html", t=t, events=events, rows=rows, kinds=KINDS, today=date.today(),
                           weekly_prizes=WEEKLY_PRIZES, kickoff_prizes=KICKOFF_PRIZES, team_bonus=TEAM_BONUS)

#Round Routes
def to_team_id(value):
    value = (value or "").strip()
    return int(value) if value.isdigit() else None


def to_table_count(value):
    value = (value or "").strip()
    if not value.isdigit() or int(value) < 1:
        raise PairingError("Enter a table count of at least 1.")
    return int(value)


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


def add_pasted_substitute(team, game, side):
    """Turn a pasted player who isn't on `team`'s roster into a roster substitute.
    Reuses the school's existing player with that Lichess username if there is one,
    otherwise creates the player. Returns the player id. Raises PairingError if the
    player can't join this team; the caller's rollback undoes anything added here."""
    name = request.form.get(f"{side}_new_name_{game.id}", "").strip()
    username = request.form.get(f"{side}_new_username_{game.id}", "").strip()
    raw_rating = request.form.get(f"{side}_new_rating_{game.id}", "").strip()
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


def save_match_lineup(match):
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
        result = request.form.get(f"result_{game.id}", "")
        if result and result not in RESULTS:
            raise PairingError(f"Board {game.board}: choose a valid result.")
        home_score, away_score, home_present, away_present = (
            RESULTS[result] if result else (None, None, None, None)
        )

        for side, present in (("home", home_present), ("away", away_present)):
            team = teams[side]
            raw_player_id = request.form.get(f"{side}_player_{game.id}", "").strip()
            if raw_player_id == "new" and present is not False:
                player_id = add_pasted_substitute(team, game, side)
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


@bp.route("/tournaments/<int:tournament_id>/rounds/<int:number>", methods=["GET", "POST"])
def round_page(tournament_id, number):
    t = db.get_or_404(Tournament, tournament_id)
    if not 1 <= number <= t.num_rounds:
        abort(404)

    if request.method == "POST":
        try:
            action = request.form.get("action")
            if action == "create":
                create_round(t, number, to_table_count(request.form.get("num_tables")))
                warnings = []
                db.session.commit()
                flash(f"Round {number} created.")
            elif action == "resize":
                resize_round(t, number, to_table_count(request.form.get("num_tables")))
                db.session.commit()
                warnings = []
                flash(f"Round {number} table count updated.")
            elif action == "lineup":
                rd = get_round(t, number)
                if rd is None:
                    raise PairingError(f"Round {number} hasn't been created yet.")
                require_round_unlocked(t, number)
                match_id = to_team_id(request.form.get("match_id"))
                match = next(
                    (match for match in rd.matches if match.id == match_id),
                    None,
                )
                if match is None:
                    raise PairingError("That match does not exist in this round.")
                save_match_lineup(match)
                db.session.commit()
                warnings = []
                flash(f"Table {match.table_number} lineup saved.")
            elif action == "add_match":
                home_id = to_team_id(request.form.get("home_team"))
                away_id = to_team_id(request.form.get("away_team"))
                table, warnings = add_match(t, number, home_id, away_id)
                db.session.commit()
                flash(f"Added table {table}. Any byes those teams had in round {number} were removed.")
            elif action == "clear":
                clear_round(t, number)
                db.session.commit()
                warnings = []
                flash(f"Round {number} pairings, lineups, and results cleared. Requested and late-join byes were kept.")
            elif action == "generate":
                notes, warnings = apply_generated_pairings(t, number)
                db.session.commit()
                flash("Suggested pairings generated. Review and edit them below, then save.")
                for n in notes:
                    flash("Note: " + n)
            elif action == "save":
                existing_bye_sources = {
                    bye.team_id: bye.source
                    for bye in round_byes(t, number)
                }
                slots = {
                    m.table_number: (
                        to_team_id(request.form.get(f"home_{m.table_number}")),
                        to_team_id(request.form.get(f"away_{m.table_number}")),
                    )
                    for m in round_pairings(t, number)
                }
                byes = []
                i = 1
                while f"bye_team_{i}" in request.form:
                    team_id = to_team_id(request.form.get(f"bye_team_{i}"))
                    bye_type = request.form.get(f"bye_type_{i}", "")
                    source = existing_bye_sources.get(team_id)
                    byes.append((team_id, bye_type, source) if source else (team_id, bye_type))
                    i += 1
                warnings = set_round_pairings(t, number, slots, byes)
                db.session.commit()
                flash("Pairings saved.")
            else:
                raise PairingError("Unknown round action.")
        except PairingError as err:
            db.session.rollback()
            flash(str(err))
        else:
            for w in warnings:
                flash("Warning: " + w)
        return redirect(url_for("main.round_page", tournament_id=t.id, number=number))

    matches = round_pairings(t, number)
    seeds = seeded_teams(t.id)
    team_match_points = {
        row["team"].id: row["mp"]
        for row in team_standings(t, before_round=number)
    }
    bye_rows = [
        {
            "team_id": b.team_id,
            "bye_type": b.bye_type,
            "source": b.source,
            "team": b.team,
        }
        for b in round_byes(t, number)
    ]
    bye_rows += [
        {"team_id": None, "bye_type": "half", "source": None, "team": None}
    ] * max(1, 3 - len(bye_rows))
    return render_template(
        "round.html",
        t=t,
        number=number,
        seeds=seeds,
        team_match_points=team_match_points,
        team_label=team_labels(seeds, team_match_points),
        roster_players={
            seed.team.id: seed.team.roster
            for seed in seeds
        },
        matches=matches,
        bye_rows=bye_rows,
        result_codes=list(RESULTS),
        lock_problem=round_lock_problem(t, number),
        pairing_block=previous_round_problem(t, number),
        unplaced_seeds=[
            s for s in seeds
            if not any(s.team.id in (m.home_team_id, m.away_team_id) for m in matches)
        ],
        bye_by_team={b.team_id: b.bye_type for b in round_byes(t, number)},
    )
