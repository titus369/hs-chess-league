from collections import defaultdict

from sqlalchemy.orm import joinedload, selectinload

from .models import BOARDS, Game, Match, Player, Round, match_points_for
from .rosters import load_teams


def load_rounds(tournament, before_round=None):
    """A tournament's rounds in order, with their tables, games and byes loaded in
    a few queries (rounds before `before_round` only, if given)."""
    query = (
        Round.query.filter_by(tournament_id=tournament.id)
        .order_by(Round.number)
        .options(selectinload(Round.matches).selectinload(Match.games), selectinload(Round.byes))
    )
    if before_round is not None:
        query = query.filter(Round.number < before_round)
    return query.all()


def team_standings(tournament, before_round=None, sort="rating"):
    return build_team_standings(load_teams(tournament.id), load_rounds(tournament, before_round), sort)

def build_team_standings(teams, rounds, sort="rating"):
    """One row per team, ranked 1..N by row position (the rank is the row, not a place).

    Teams are ordered by match points, then by average rating (sort="rating") or by
    tiebreak and then rating (sort="tiebreaks"). The tiebreak is the sum, over the
    team's completed matches, of its game points times the opponent's current match
    points. Byes add nothing to it. A bye counts toward a team's score only once its
    round has been reached (that round or a later one has a finished match); byes
    scheduled for later rounds are shown but not counted."""
    rows = {
        t.id: {"team": t, "mp": 0.0, "gp": 0.0, "played": 0, "byes": 0, "tb": 0.0} for t in teams
    }

    results = []  # (team_id, opponent_id, game points) for each completed match side
    for rd in rounds:
        for m in rd.matches:
            if not m.is_complete:
                continue
            sides = ((m.home_team_id, m.away_team_id, m.home_game_points),
                     (m.away_team_id, m.home_team_id, m.away_game_points))
            for team_id, opponent_id, gp in sides:
                row = rows[team_id]
                row["gp"] += gp
                row["mp"] += match_points_for(gp)
                row["played"] += 1
                results.append((team_id, opponent_id, gp))

    reached = max((rd.number for rd in rounds if any(m.is_complete for m in rd.matches)), default=0)
    for rd in rounds:
        if rd.number > reached:
            continue
        for bye in rd.byes:
            row  = rows[bye.team_id]
            row["mp"] += bye.match_points
            row["gp"] += bye.game_points
            row["byes"] += 1

    for team_id, opponent_id, gp in results:
        rows[team_id]["tb"] += gp * rows[opponent_id]["mp"]

    if sort == "tiebreaks":
        key = lambda r: (-r["mp"], -r["tb"], -r["team"].avg_rating, r["team"].name)  # noqa: E731
    else:
        key = lambda r: (-r["mp"], -r["team"].avg_rating, r["team"].name)  # noqa: E731
    ordered = sorted(rows.values(), key=key)
    for position, r in enumerate(ordered, start=1):
        r["rank"] = position
    return ordered

def board_standings(tournament):
    games = (
        Game.query.join(Match, Game.match_id == Match.id)
        .join(Round, Match.round_id == Round.id)
        .filter(Round.tournament_id == tournament.id, Game.home_score.isnot(None))
        .options(joinedload(Game.home_player).joinedload(Player.school),
                 joinedload(Game.away_player).joinedload(Player.school))
        .all()
    )
    return build_board_standings(games)

def build_board_standings(games):
    stats = {}
    for g in games:
        for player, score in ((g.home_player, g.home_score), (g.away_player, g.away_score)):
            if player is None:
                continue
            row = stats.setdefault(player.id, {"player": player, "points": 0.0, "games": 0, "board": 0},)
            row["points"] += score
            row["games"] += 1
            row["board"] = max(row["board"], g.board)

    by_board = defaultdict(list)
    for row in stats.values():
        by_board[row["board"]].append(row)

    return {
        b: sorted(by_board.get(b, []), key=lambda row: (-row["points"], row["player"].name))
        for b in range(1, BOARDS + 1)
    }

RESULT_LETTER = {1.0: "W", 0.5: "D", 0.0: "L"}


def wallchart(tournament, sort="rating"):
    """Team standings plus, for each team, one cell per round of the tournament."""
    rounds = load_rounds(tournament)
    standings = build_team_standings(load_teams(tournament.id), rounds, sort)
    return build_wallchart(standings, rounds, tournament.num_rounds)


def build_wallchart(standings, rounds, num_rounds):
    """Each standings row gets "line" (its place in the chart, used to refer to
    opponents) and "rounds": a list with one cell per round, or None.

    A match cell: {"kind": "match", "opponent", "line", "side" ("H"/"A"),
    "result" ("W"/"D"/"L", or None until the match is complete), "score"
    ("3-1" from this team's side, or None)}. A bye cell: {"kind": "bye",
    "bye_type" ("full"/"half"/"zero"), "points"}."""
    line = {row["team"].id: n for n, row in enumerate(standings, start=1)}
    cells = {team_id: {} for team_id in line}
    for rd in rounds:
        for m in rd.matches:
            if m.home_team_id is None or m.away_team_id is None:
                continue
            done = m.is_complete
            for team_id, opponent, side, gp, opp_gp, mp in (
                (m.home_team_id, m.away_team, "H", m.home_game_points, m.away_game_points, m.home_match_points),
                (m.away_team_id, m.home_team, "A", m.away_game_points, m.home_game_points, m.away_match_points),
            ):
                cells.setdefault(team_id, {})[rd.number] = {
                    "kind": "match",
                    "opponent": opponent,
                    "line": line.get(opponent.id),
                    "side": side,
                    "result": RESULT_LETTER[mp] if done else None,
                    "score": f"{gp:g}-{opp_gp:g}" if done else None,
                }
        for bye in rd.byes:
            cells.setdefault(bye.team_id, {})[rd.number] = {
                "kind": "bye",
                "bye_type": bye.bye_type,
                "points": bye.match_points,
            }
    for row in standings:
        row["line"] = line[row["team"].id]
        team_cells = cells[row["team"].id]
        row["rounds"] = [team_cells.get(n) for n in range(1, num_rounds + 1)]
    return standings
