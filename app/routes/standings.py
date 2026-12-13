"""Standings, in three tabs: team (with the wallchart), individual (by board)
and the individual grand prix."""
from datetime import date

from flask import flash, redirect, render_template, request, url_for

from ..grand_prix import (
    KICKOFF_PRIZES,
    KINDS,
    TEAM_BONUS,
    WEEKLY_PRIZES,
    GrandPrixError,
    add_arena,
    grand_prix_standings,
    remove_arena,
)
from ..models import BOARDS
from ..standings import board_standings, wallchart
from . import bp, saving, tournament_or_404


@bp.get("/tournaments/<int:tournament_id>/standings")
def standings(tournament_id):
    t = tournament_or_404(tournament_id)
    return redirect(url_for("main.standings_team", tournament_id=t.id))


@bp.get("/tournaments/<int:tournament_id>/standings/team")
def standings_team(tournament_id):
    t = tournament_or_404(tournament_id)
    sort = "tiebreaks" if request.args.get("sort") == "tiebreaks" else "rating"
    return render_template("standings_team.html", t=t, tab="team", sort=sort, standings=wallchart(t, sort))


@bp.get("/tournaments/<int:tournament_id>/standings/individual")
def standings_individual(tournament_id):
    t = tournament_or_404(tournament_id)
    board = request.args.get("board", type=int)
    board = board if board in range(1, BOARDS + 1) else 1
    return render_template("standings_individual.html", t=t, tab="individual", board=board,
                           boards=range(1, BOARDS + 1), rows=board_standings(t)[board])


def _arena_action(t, action):
    """Add or remove an arena. Returns a message for the director."""
    if action == "add":
        raw_date = request.form.get("event_date", "").strip()
        try:
            event_date = date.fromisoformat(raw_date) if raw_date else None
        except ValueError:
            raise GrandPrixError(f"'{raw_date}' isn't a date.") from None
        event, created = add_arena(t, request.form.get("arena_id"), request.form.get("kind"), event_date)
        verb = "added" if created else "re-imported; its earlier results were replaced"
        return f"Arena {event.arena_id} ({event.label}) {verb}. {len(event.results)} players took part."
    if action == "remove":
        event = remove_arena(t, request.form.get("event_id", type=int))
        return f"Arena {event.arena_id} ({event.label}) removed from the grand prix."
    raise GrandPrixError("Unknown grand prix action.")


@bp.route("/tournaments/<int:tournament_id>/standings/grand-prix", methods=["GET", "POST"])
def standings_grand_prix(tournament_id):
    t = tournament_or_404(tournament_id)
    if request.method == "POST":
        with saving(GrandPrixError):
            flash(_arena_action(t, request.form.get("action")))
        return redirect(url_for("main.standings_grand_prix", tournament_id=t.id))
    events, rows = grand_prix_standings(t)
    return render_template("grand_prix.html", t=t, tab="grand_prix", events=events, rows=rows, kinds=KINDS,
                           today=date.today(), weekly_prizes=WEEKLY_PRIZES, kickoff_prizes=KICKOFF_PRIZES,
                           team_bonus=TEAM_BONUS)
