"""Teams and byes: the team list, adding a team, each team's roster and byes,
editing a roster, and a team's round-by-round history."""
from flask import flash, redirect, render_template, request, url_for

from ..byes import byes_by_team, set_team_bye, team_bye_rows
from ..models import MAX_HALF_BYES, School
from ..pairings import first_unpaired_round, late_join_bye_plan
from ..rosters import roster_report, seeded_teams
from ..teams import (
    NEW_ROSTER_ROWS,
    add_team,
    edit_team_roster,
    remove_roster_player,
    school_players_for,
    team_game_counts,
    team_history,
)
from . import bp, flash_all, saving, team_or_404, tournament_or_404


@bp.get("/tournaments/<int:tournament_id>/teams")
def teams(tournament_id):
    t = tournament_or_404(tournament_id)
    join_round = first_unpaired_round(t)
    late_byes = late_join_bye_plan(join_round)
    return render_template(
        "teams.html",
        t=t,
        seeds=seeded_teams(t.id),
        byes=byes_by_team(t),
        schools=School.query.order_by(School.name).all(),
        join_round=join_round,
        late_byes=late_byes,
        max_half_byes=MAX_HALF_BYES,
        half_byes_left=MAX_HALF_BYES - sum(1 for _, bye_type in late_byes if bye_type == "half"),
    )


@bp.post("/tournaments/<int:tournament_id>/teams", endpoint="add_team")
def add_team_page(tournament_id):
    t = tournament_or_404(tournament_id)
    with saving():
        _, notes = add_team(t, request.form)
        flash_all(notes)
    return redirect(url_for("main.teams", tournament_id=t.id))


@bp.get("/tournaments/<int:tournament_id>/teams/<int:team_id>/roster")
def team_roster(tournament_id, team_id):
    t = tournament_or_404(tournament_id)
    team = team_or_404(t, team_id)
    roster = next(roster for roster in roster_report(t.id) if roster.team_id == team.id)
    return render_template("team_roster.html", t=t, team=team, roster=roster,
                           bye_rounds=team_bye_rows(t, team), game_counts=team_game_counts(team),
                           max_half_byes=MAX_HALF_BYES)


@bp.post("/tournaments/<int:tournament_id>/teams/<int:team_id>/roster/<int:player_id>/remove",
         endpoint="remove_roster_player")
def remove_roster_player_page(tournament_id, team_id, player_id):
    t = tournament_or_404(tournament_id)
    team = team_or_404(t, team_id)
    with saving():
        name = remove_roster_player(team, player_id)
        flash(f"Removed {name} from {team.name}'s roster.")
    return redirect(url_for("main.team_roster", tournament_id=t.id, team_id=team.id))


@bp.post("/tournaments/<int:tournament_id>/teams/<int:team_id>/roster/byes")
def update_team_bye(tournament_id, team_id):
    t = tournament_or_404(tournament_id)
    team = team_or_404(t, team_id)
    raw_number = request.form.get("round_number", "").strip()
    with saving():
        flash_all(set_team_bye(t, team, int(raw_number) if raw_number.isdigit() else 0,
                               request.form.get("bye_type", "")))
    return redirect(url_for("main.team_roster", tournament_id=t.id, team_id=team.id))


@bp.get("/tournaments/<int:tournament_id>/teams/<int:team_id>/history", endpoint="team_history")
def team_history_page(tournament_id, team_id):
    t = tournament_or_404(tournament_id)
    team = team_or_404(t, team_id)
    return render_template("team_history.html", t=t, team=team, history=team_history(t, team))


@bp.route("/tournaments/<int:tournament_id>/teams/<int:team_id>/edit", methods=["GET", "POST"])
def edit_team(tournament_id, team_id):
    t = tournament_or_404(tournament_id)
    team = team_or_404(t, team_id)
    if request.method == "POST":
        with saving():
            edit_team_roster(team, request.form)
            flash("Team and roster updated.")
            return redirect(url_for("main.team_roster", tournament_id=t.id, team_id=team.id))
        return redirect(url_for("main.edit_team", tournament_id=t.id, team_id=team.id))
    current_player_ids = {entry.player_id for entry in team.roster}
    return render_template(
        "edit_team.html",
        team=team,
        entries=team.roster,
        new_rows=range(1, NEW_ROSTER_ROWS + 1),
        game_counts=team_game_counts(team),
        school_players=[p for p in school_players_for(team)
                        if p.id not in current_player_ids and p.blocking_core_team(team) is None],
    )
