"""Pairings: the round pages, where teams are paired and lineups and results entered."""
from flask import abort, redirect, render_template, request, url_for

from ..forms import to_id, to_table_count
from ..lineups import RESULTS, save_lineup
from ..pairings import (
    PairingError,
    add_match,
    apply_generated_pairings,
    clear_round,
    create_round,
    previous_round_problem,
    resize_round,
    round_byes,
    round_has_pairings,
    round_lock_problem,
    round_pairings,
    set_round_pairings,
    team_labels,
)
from ..rosters import seeded_teams
from ..standings import load_rounds, team_standings
from ..tournaments import pairings_round_number
from . import bp, flash_all, saving, tournament_or_404


@bp.get("/tournaments/<int:tournament_id>/pairings")
def pairings(tournament_id):
    """Open the round being played, or the most recent completed round."""
    t = tournament_or_404(tournament_id)
    return redirect(url_for("main.round_page", tournament_id=t.id, number=pairings_round_number(t)))


def _saved_byes(t, number):
    """The round page's bye rows, keeping each existing bye's source."""
    existing_sources = {bye.team_id: bye.source for bye in round_byes(t, number)}
    byes, i = [], 1
    while f"bye_team_{i}" in request.form:
        team_id = to_id(request.form.get(f"bye_team_{i}"))
        bye_type = request.form.get(f"bye_type_{i}", "")
        source = existing_sources.get(team_id)
        byes.append((team_id, bye_type, source) if source else (team_id, bye_type))
        i += 1
    return byes


def _round_action(t, number, action):
    """Carry out one round-page form. Returns messages for the director."""
    max_tables = max(len(t.teams), 1)
    if action == "create":
        create_round(t, number, to_table_count(request.form.get("num_tables"), max_tables))
        return [f"Round {number} created."]
    if action == "resize":
        resize_round(t, number, to_table_count(request.form.get("num_tables"), max_tables))
        return [f"Round {number} table count updated."]
    if action == "lineup":
        match, notes = save_lineup(t, number, request.form.get("match_id"), request.form)
        return [f"Table {match.table_number} lineup saved.", *notes]
    if action == "add_match":
        table, warnings = add_match(t, number, to_id(request.form.get("home_team")),
                                    to_id(request.form.get("away_team")))
        return [f"Added table {table}. Any byes those teams had in round {number} were removed.",
                *("Warning: " + w for w in warnings)]
    if action == "clear":
        clear_round(t, number)
        return [f"Round {number} pairings, lineups, and results cleared. Requested and late-join byes were kept."]
    if action == "generate":
        notes, warnings = apply_generated_pairings(t, number)
        return ["Suggested pairings generated. Review and edit them below, then save.",
                *("Note: " + n for n in notes), *("Warning: " + w for w in warnings)]
    if action == "save":
        slots = {
            m.table_number: (to_id(request.form.get(f"home_{m.table_number}")),
                             to_id(request.form.get(f"away_{m.table_number}")))
            for m in round_pairings(t, number)
        }
        warnings = set_round_pairings(t, number, slots, _saved_byes(t, number))
        return ["Pairings saved.", *("Warning: " + w for w in warnings)]
    raise PairingError("Unknown round action.")


def _round_status(rd):
    """For the round switcher: 'complete', 'paired', or None (not paired yet)."""
    if rd is not None and rd.is_complete:
        return "complete"
    return "paired" if round_has_pairings(rd) else None


@bp.route("/tournaments/<int:tournament_id>/rounds/<int:number>", methods=["GET", "POST"])
def round_page(tournament_id, number):
    t = tournament_or_404(tournament_id)
    if not 1 <= number <= t.num_rounds:
        abort(404)

    if request.method == "POST":
        with saving():
            flash_all(_round_action(t, number, request.form.get("action")))
        return redirect(url_for("main.round_page", tournament_id=t.id, number=number))

    matches = round_pairings(t, number)
    seeds = seeded_teams(t.id)
    team_match_points = {row["team"].id: row["mp"] for row in team_standings(t, before_round=number)}
    byes = round_byes(t, number)
    bye_rows = [{"team_id": b.team_id, "bye_type": b.bye_type, "source": b.source, "team": b.team} for b in byes]
    bye_rows += [{"team_id": None, "bye_type": "half", "source": None, "team": None}] * max(1, 3 - len(bye_rows))
    rounds_by_number = {rd.number: rd for rd in load_rounds(t)}
    return render_template(
        "round.html",
        t=t,
        number=number,
        round_status={n: _round_status(rounds_by_number.get(n)) for n in range(1, t.num_rounds + 1)},
        seeds=seeds,
        team_match_points=team_match_points,
        team_label=team_labels(seeds, team_match_points),
        roster_players={seed.team.id: seed.team.roster for seed in seeds},
        matches=matches,
        bye_rows=bye_rows,
        result_codes=list(RESULTS),
        lock_problem=round_lock_problem(t, number),
        pairing_block=previous_round_problem(t, number),
        unplaced_seeds=[s for s in seeds
                        if not any(s.team.id in (m.home_team_id, m.away_team_id) for m in matches)],
        bye_by_team={b.team_id: b.bye_type for b in byes},
    )
