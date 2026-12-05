"""Team standings and individual board standings."""
import pytest

from app.standings import board_standings, team_standings, wallchart

WIN_3_1 = ["1-0", "1-0", "1-0", "0-1"]
DRAW = ["1-0", "1-0", "0-1", "0-1"]


@pytest.fixture
def four(league):
    """A tournament with four teams, strongest first."""
    t = league.tournament()
    teams = [league.team(t, name, ratings=(r,) * 4)
             for name, r in (("Alpha", 1800), ("Bravo", 1700), ("Charlie", 1600), ("Delta", 1500))]
    return t, teams


def rows(t, **kwargs):
    return {row["team"].name: row for row in team_standings(t, **kwargs)}


class TestTeamStandings:
    def test_teams_without_games_start_at_zero(self, four):
        t, teams = four
        standings = team_standings(t)
        for row in standings:
            assert (row["mp"], row["gp"], row["played"], row["byes"]) == (0, 0, 0, 0)
        # With no results, teams are listed (and ranked) by rating.
        assert [row["team"] for row in standings] == teams
        assert [row["rank"] for row in standings] == [1, 2, 3, 4]

    def test_win_and_loss(self, league, four):
        t, (a, b, c, d) = four
        league.pair(t, 1, [(a, b), (c, d)])
        league.set_results(league.match_of(t, 1, a), WIN_3_1)
        r = rows(t)
        assert (r["Alpha 1"]["mp"], r["Alpha 1"]["gp"], r["Alpha 1"]["played"]) == (1.0, 3.0, 1)
        assert (r["Bravo 1"]["mp"], r["Bravo 1"]["gp"], r["Bravo 1"]["played"]) == (0.0, 1.0, 1)

    def test_two_two_is_a_drawn_match(self, league, four):
        t, (a, b, c, d) = four
        league.pair(t, 1, [(a, b), (c, d)])
        league.set_results(league.match_of(t, 1, a), DRAW)
        r = rows(t)
        assert r["Alpha 1"]["mp"] == r["Bravo 1"]["mp"] == 0.5

    def test_incomplete_match_is_not_counted(self, league, four):
        t, (a, b, c, d) = four
        league.pair(t, 1, [(a, b), (c, d)])
        league.set_results(league.match_of(t, 1, a), ["1-0", "1-0", "1-0", None])
        r = rows(t)
        assert (r["Alpha 1"]["mp"], r["Alpha 1"]["gp"], r["Alpha 1"]["played"]) == (0, 0, 0)

    def test_results_accumulate_over_rounds(self, league, four):
        t, (a, b, c, d) = four
        league.pair(t, 1, [(a, b), (c, d)])
        league.set_results(league.match_of(t, 1, a), WIN_3_1)
        league.set_results(league.match_of(t, 1, c), DRAW)
        league.pair(t, 2, [(a, c), (b, d)])
        league.set_results(league.match_of(t, 2, a), ["0.5-0.5"] * 4)
        league.set_results(league.match_of(t, 2, b), ["0-1"] * 4)
        r = rows(t)
        assert (r["Alpha 1"]["mp"], r["Alpha 1"]["gp"], r["Alpha 1"]["played"]) == (1.5, 5.0, 2)
        assert (r["Delta 1"]["mp"], r["Delta 1"]["gp"]) == (1.5, 6.0)

    @pytest.mark.parametrize("bye_type, mp, gp", [("full", 1.0, 2.5), ("half", 0.5, 2.0), ("zero", 0.0, 0.0)])
    def test_byes_score_once_their_round_has_a_result(self, league, bye_type, mp, gp):
        t = league.tournament()
        a, b, c = (league.team(t, n) for n in ("Alpha", "Bravo", "Charlie"))
        league.pair(t, 1, [(a, b)], byes=[(c, bye_type)])
        assert rows(t)["Charlie 1"]["mp"] == 0  # round 1 has no results yet
        league.set_results(league.match_of(t, 1, a), WIN_3_1)
        row = rows(t)["Charlie 1"]
        assert (row["mp"], row["gp"], row["byes"], row["played"]) == (mp, gp, 1, 0)

    def test_future_requested_byes_are_not_counted_yet(self, league, four):
        t, (a, b, c, d) = four
        league.add_bye(t, 3, a, "half")
        assert rows(t)["Alpha 1"]["byes"] == 0

    def test_before_round_counts_only_earlier_rounds_including_their_byes(self, league):
        t = league.tournament()
        a, b, c = (league.team(t, n) for n in ("Alpha", "Bravo", "Charlie"))
        league.pair(t, 1, [(a, b)], byes=[(c, "full")])
        league.set_results(league.match_of(t, 1, a), WIN_3_1)
        league.pair(t, 2, [(a, c)], byes=[(b, "full")])
        league.set_results(league.match_of(t, 2, a), ["1-0"] * 4)
        before_2 = rows(t, before_round=2)
        assert (before_2["Alpha 1"]["mp"], before_2["Charlie 1"]["mp"], before_2["Bravo 1"]["mp"]) == (1.0, 1.0, 0.0)
        assert rows(t, before_round=1)["Alpha 1"]["mp"] == 0
        assert rows(t)["Alpha 1"]["mp"] == 2.0

    def test_sorted_by_match_points(self, league, four):
        t, (a, b, c, d) = four
        league.pair(t, 1, [(a, b), (c, d)])
        league.set_results(league.match_of(t, 1, a), ["0-1"] * 4)
        league.set_results(league.match_of(t, 1, c), ["0-1"] * 4)
        assert [row["team"] for row in team_standings(t)][:2] == [b, d]

    def test_equal_match_points_are_ordered_by_rating(self, league, four):
        t, (a, b, c, d) = four
        league.pair(t, 1, [(a, b), (c, d)])
        league.set_results(league.match_of(t, 1, a), ["0-1"] * 4)
        league.set_results(league.match_of(t, 1, c), ["0-1"] * 4)
        ordered = [row["team"] for row in team_standings(t)]
        assert ordered == [b, d, a, c]
        assert [row["rank"] for row in team_standings(t)] == [1, 2, 3, 4]

    def test_rank_is_the_row_even_when_teams_are_tied(self, league):
        t = league.tournament()
        a, b, c = (league.team(t, n, ratings=(1500,) * 4) for n in ("Alpha", "Bravo", "Charlie"))
        league.pair(t, 1, [(a, b)], byes=[(c, "zero")])
        league.set_results(league.match_of(t, 1, a), ["0-1"] * 4)
        assert [(row["team"].name, row["rank"]) for row in team_standings(t)] == [
            ("Bravo 1", 1), ("Alpha 1", 2), ("Charlie 1", 3)]

    def test_rating_sort_ignores_game_points_and_tiebreaks(self, league, four):
        t, (a, b, c, d) = four
        league.pair(t, 1, [(a, b), (c, d)])
        league.set_results(league.match_of(t, 1, a), ["1-0", "1-0", "0.5-0.5", "0-1"])  # Alpha 2.5
        league.set_results(league.match_of(t, 1, c), ["1-0"] * 4)                       # Charlie 4
        assert [row["team"] for row in team_standings(t)][:2] == [a, c]

    def test_tiebreak_is_game_points_times_the_opponents_match_points(self, league, four):
        t, (a, b, c, d) = four
        league.pair(t, 1, [(a, b), (c, d)])
        league.set_results(league.match_of(t, 1, a), WIN_3_1)   # Alpha 3 gp, beat Bravo
        league.set_results(league.match_of(t, 1, c), WIN_3_1)   # Charlie 3 gp, beat Delta
        league.pair(t, 2, [(a, c), (b, d)])
        league.set_results(league.match_of(t, 2, a), WIN_3_1)   # Alpha beats Charlie again
        league.set_results(league.match_of(t, 2, b), DRAW)      # Bravo 2 gp vs Delta 2 gp
        r = rows(t)
        # Final match points: Alpha 2, Charlie 1, Bravo 0.5, Delta 0.5.
        # Alpha: 3 x Bravo (0.5) + 3 x Charlie (1) = 4.5; Charlie: 3 x Delta (0.5) + 1 x Alpha (2) = 3.5
        assert (r["Alpha 1"]["mp"], r["Alpha 1"]["tb"]) == (2.0, 4.5)
        assert (r["Charlie 1"]["mp"], r["Charlie 1"]["tb"]) == (1.0, 3.5)

    def test_tiebreak_sort_orders_equal_match_points_by_tiebreak_then_rating(self, league, four):
        t, (a, b, c, d) = four
        league.pair(t, 1, [(a, b), (c, d)])
        league.set_results(league.match_of(t, 1, a), ["0-1"] * 4)   # Bravo beats Alpha 4-0
        league.set_results(league.match_of(t, 1, c), WIN_3_1)       # Charlie beats Delta 3-1
        league.pair(t, 2, [(a, d), (b, c)])
        league.set_results(league.match_of(t, 2, a), ["0-1"] * 4)   # Delta beats Alpha
        league.set_results(league.match_of(t, 2, b), ["0-1"] * 4)   # Charlie beats Bravo
        # Charlie 2 mp, Bravo 1, Delta 1, Alpha 0.
        by_rating = [row["team"] for row in team_standings(t)]
        by_tiebreak = [row["team"] for row in team_standings(t, sort="tiebreaks")]
        assert by_rating == [c, b, d, a]                            # Bravo outrates Delta
        assert rows(t)["Bravo 1"]["tb"] == 4 * 0 + 0 * 2            # lost to Charlie, beat Alpha (0 mp)
        assert rows(t)["Delta 1"]["tb"] == 1 * 2 + 4 * 0            # 1 gp vs Charlie, 4 vs Alpha
        assert by_tiebreak == [c, d, b, a]
        assert [row["rank"] for row in team_standings(t, sort="tiebreaks")] == [1, 2, 3, 4]

    def test_equal_tiebreaks_fall_back_to_rating(self, league, four):
        t, teams = four
        assert [row["team"] for row in team_standings(t, sort="tiebreaks")] == teams

    def test_byes_add_nothing_to_the_tiebreak_but_count_in_the_opponents_match_points(self, league, four):
        t, (a, b, c, d) = four
        league.pair(t, 1, [(a, b)], byes=[(c, "full"), (d, "full")])
        league.set_results(league.match_of(t, 1, a), WIN_3_1)
        r = rows(t)
        assert r["Charlie 1"]["tb"] == 0 and r["Delta 1"]["tb"] == 0
        assert r["Alpha 1"]["tb"] == 0                      # Bravo has 0 match points
        league.pair(t, 2, [(b, c)], byes=[(a, "full"), (d, "zero")])
        league.set_results(league.match_of(t, 2, b), WIN_3_1)
        # Bravo: 1 gp x Alpha (win + full bye = 2) + 3 gp x Charlie (full bye = 1) = 5
        assert rows(t)["Bravo 1"]["tb"] == 1 * 2.0 + 3 * 1.0

    def test_a_future_bye_is_not_counted_until_its_round_is_reached(self, league, four):
        t, (a, b, c, d) = four
        league.pair(t, 1, [(a, b), (c, d)])
        league.add_bye(t, 2, a, "full")
        assert rows(t)["Alpha 1"]["mp"] == 0 and rows(t)["Alpha 1"]["byes"] == 0
        league.set_results(league.match_of(t, 1, a), WIN_3_1)
        assert rows(t)["Alpha 1"]["mp"] == 1.0              # round 2 not reached yet
        league.set_results(league.match_of(t, 1, c), WIN_3_1)
        league.pair(t, 2, [(b, c)], byes=[(a, "full")])
        league.set_results(league.match_of(t, 2, b), WIN_3_1)
        assert (rows(t)["Alpha 1"]["mp"], rows(t)["Alpha 1"]["byes"]) == (2.0, 1)

    def test_before_round_ignores_byes_in_rounds_without_results(self, league, four):
        t, (a, b, c, d) = four
        league.pair(t, 1, [(a, b)], byes=[(c, "full"), (d, "full")])      # round 1 has no results yet
        assert rows(t, before_round=2)["Charlie 1"]["mp"] == 0
        league.set_results(league.match_of(t, 1, a), WIN_3_1)
        assert rows(t, before_round=2)["Charlie 1"]["mp"] == 1.0

    def test_other_tournaments_are_ignored(self, league, four):
        t, (a, b, c, d) = four
        other = league.tournament("Other")
        x, y = league.team(other, "Xray"), league.team(other, "Yankee")
        league.pair(other, 1, [(x, y)])
        league.set_results(league.match_of(other, 1, x), ["1-0"] * 4)
        assert {row["team"] for row in team_standings(t)} == {a, b, c, d}
        assert all(row["mp"] == 0 for row in team_standings(t))


class TestBoardStandings:
    @pytest.fixture
    def match(self, league):
        t = league.tournament()
        home, away = league.team(t, "Home"), league.team(t, "Away")
        league.pair(t, 1, [(home, away)])
        return t, league.match_of(t, 1, home)

    def by_name(self, t):
        return {row["player"].name: (board, row["points"], row["games"])
                for board, board_rows in board_standings(t).items() for row in board_rows}

    def test_every_board_is_listed_even_when_empty(self, league):
        t = league.tournament()
        assert board_standings(t) == {1: [], 2: [], 3: [], 4: []}

    def test_players_score_on_their_board(self, league, match):
        t, m = match
        league.set_results(m, ["1-0", "0-1", "0.5-0.5", "1-0"])
        result = self.by_name(t)
        assert result["Home 1 B1"] == (1, 1.0, 1)
        assert result["Away 1 B2"] == (2, 1.0, 1)
        assert result["Home 1 B3"] == result["Away 1 B3"] == (3, 0.5, 1)
        assert result["Away 1 B4"] == (4, 0.0, 1)

    def test_unscored_games_are_ignored(self, league, match):
        t, m = match
        league.set_results(m, ["1-0", None, None, None])
        assert set(self.by_name(t)) == {"Home 1 B1", "Away 1 B1"}

    def test_forfeit_win_counts_and_absent_player_is_not_listed(self, league, match):
        t, m = match
        league.set_results(m, ["1F-0F", "0F-1F", "0F-0F", None])
        result = self.by_name(t)
        assert result["Home 1 B1"] == (1, 1.0, 1) and "Away 1 B1" not in result
        assert result["Away 1 B2"] == (2, 1.0, 1) and "Home 1 B2" not in result
        assert "Home 1 B3" not in result and "Away 1 B3" not in result

    def test_player_qualifies_for_the_lowest_board_played_with_all_points(self, league):
        t = league.tournament()
        home, away, third = league.team(t, "Home"), league.team(t, "Away"), league.team(t, "Third")
        league.pair(t, 1, [(home, away)])
        league.set_results(league.match_of(t, 1, home), ["1-0"] * 4)
        star = home.core_players[0]
        league.pair(t, 2, [(home, third)])
        players = [p.id for p in home.core_players]
        players[0], players[2] = players[2], players[0]  # star moves down to board 3
        league.set_results(league.match_of(t, 2, home), ["1-0"] * 4, home=players)
        board, points, games = self.by_name(t)[star.name]
        assert (board, points, games) == (3, 2.0, 2)
        assert star.name not in [row["player"].name for row in board_standings(t)[1]]

    def test_each_board_is_sorted_by_points_then_name(self, league):
        t = league.tournament()
        teams = [league.team(t, n) for n in ("Alpha", "Bravo", "Charlie", "Delta")]
        league.pair(t, 1, [(teams[0], teams[1]), (teams[2], teams[3])])
        league.set_results(league.match_of(t, 1, teams[0]), ["0-1"] * 4)
        league.set_results(league.match_of(t, 1, teams[2]), ["1-0"] * 4)
        names = [row["player"].name for row in board_standings(t)[1]]
        assert names == ["Bravo 1 B1", "Charlie 1 B1", "Alpha 1 B1", "Delta 1 B1"]

    def test_other_tournaments_are_ignored(self, league, match):
        t, m = match
        league.set_results(m, ["1-0"] * 4)
        other = league.tournament("Other")
        assert board_standings(other) == {1: [], 2: [], 3: [], 4: []}


class TestWallchart:
    """Standings plus every team's opponent, side and result in each round."""

    @pytest.fixture
    def chart(self, league, four):
        t, (a, b, c, d) = four
        league.pair(t, 1, [(a, c), (b, d)])
        rd1 = league.round(t, 1)
        league.set_results(league.match_of(t, 1, a), WIN_3_1)
        league.set_results(league.match_of(t, 1, b), DRAW)
        league.pair(t, 2, [(b, a)], byes=[(c, "full"), (d, "zero")])
        assert rd1.is_complete
        return {row["team"].name: row for row in wallchart(t)}, t

    def test_rows_follow_the_standings_with_line_numbers(self, chart, four):
        rows_by_name, t = chart
        assert [r["team"].name for r in wallchart(t)] == [r["team"].name for r in team_standings(t)]
        assert [r["line"] for r in wallchart(t)] == [1, 2, 3, 4]

    def test_one_cell_per_round_of_the_tournament(self, chart):
        rows_by_name, t = chart
        assert all(len(r["rounds"]) == t.num_rounds for r in rows_by_name.values())
        assert all(cell is None for r in rows_by_name.values() for cell in r["rounds"][2:])

    def test_completed_match_shows_opponent_side_and_result(self, chart):
        rows_by_name, _ = chart
        alpha, charlie = rows_by_name["Alpha 1"], rows_by_name["Charlie 1"]
        cell = alpha["rounds"][0]
        assert (cell["kind"], cell["side"], cell["result"], cell["score"]) == ("match", "H", "W", "3-1")
        assert cell["opponent"].name == "Charlie 1" and cell["line"] == charlie["line"]
        back = charlie["rounds"][0]
        assert (back["side"], back["result"], back["score"], back["line"]) == ("A", "L", "1-3", alpha["line"])

    def test_draw(self, chart):
        rows_by_name, _ = chart
        cell = rows_by_name["Delta 1"]["rounds"][0]
        assert (cell["side"], cell["result"], cell["score"]) == ("A", "D", "2-2")

    def test_unplayed_match_shows_the_pairing_without_a_result(self, chart):
        rows_by_name, _ = chart
        cell = rows_by_name["Alpha 1"]["rounds"][1]
        assert (cell["side"], cell["opponent"].name, cell["result"], cell["score"]) == ("A", "Bravo 1", None, None)

    def test_byes(self, chart):
        rows_by_name, _ = chart
        assert rows_by_name["Charlie 1"]["rounds"][1] == {"kind": "bye", "bye_type": "full", "points": 1.0}
        assert rows_by_name["Delta 1"]["rounds"][1] == {"kind": "bye", "bye_type": "zero", "points": 0.0}

    def test_no_rounds_yet(self, four):
        t, teams = four
        chart = wallchart(t)
        assert len(chart) == 4 and all(r["rounds"] == [None] * t.num_rounds for r in chart)
