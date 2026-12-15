"""Every page renders, links between pages work, and bad URLs give 404s."""
import pytest
from helpers import flashed, page_text

from app.models import Tournament


@pytest.fixture
def season(league):
    """A tournament part-way through: 5 teams, round 1 complete, round 2
    paired with partial results, a requested bye, a late joiner and a substitute."""
    t = league.tournament(name="Fall League", rounds=5)
    for school in ("Alpha", "Bravo", "Charlie", "Delta", "Echo"):
        league.post_team(t, school)
    league.add_bye(t, 4, league.team_named(t, "Alpha 1"), "half")
    league.generate(t, 1)
    league.finish_round(t, 1, ["1-0", "0.5-0.5", "0-1", "1F-0F"])
    league.generate(t, 2)
    first = league.round(t, 2).paired_matches[0]
    league.lineup(first, ["1-0", None, None, None])
    league.post_team(t, "Foxtrot")
    league.player(league.team_named(t, "Bravo 1"), "Bravo Sub")
    return t


def all_urls(t):
    base = f"/tournaments/{t.id}"
    urls = ["/", "/tournaments/new", base, f"{base}/settings", f"{base}/pairings", f"{base}/teams",
            f"{base}/standings", f"{base}/standings/team", f"{base}/standings/team?sort=tiebreaks",
            f"{base}/standings/grand-prix"]
    urls += [f"{base}/standings/individual?board={b}" for b in range(1, 5)]
    urls += [f"/tournaments/{t.id}/rounds/{n}" for n in range(1, t.num_rounds + 1)]
    for team in t.teams:
        urls += [f"/tournaments/{t.id}/teams/{team.id}/{page}" for page in ("roster", "history", "edit")]
    return urls


def test_every_page_renders_mid_tournament(league, season):
    for url in all_urls(season):
        response = league.get(url)
        assert response.status_code == 200, url
        assert "HS Chess League" in response.get_data(as_text=True), f"{url} should extend base.html"


def test_every_page_renders_for_an_empty_tournament(league):
    t = league.tournament()
    for url in all_urls(t):
        assert league.get(url).status_code == 200, url


@pytest.mark.parametrize("path", [
    "/tournaments/999",
    "/tournaments/999/settings",
    "/tournaments/999/pairings",
    "/tournaments/999/teams",
    "/tournaments/999/standings/team",
    "/tournaments/999/standings/individual",
    "/tournaments/{t}/rounds/0",
    "/tournaments/{t}/rounds/6",
    "/tournaments/{t}/teams/999/roster",
    "/tournaments/{t}/teams/999/history",
    "/tournaments/{t}/teams/999/edit",
])
def test_unknown_pages_are_404(league, season, path):
    assert league.get(path.format(t=season.id)).status_code == 404


def test_team_from_another_tournament_is_404(league, season):
    other = league.tournament("Other")
    team = league.team(other, "Zulu")
    assert league.get(f"/tournaments/{season.id}/teams/{team.id}/roster").status_code == 404


class TestIndexAndNewTournament:
    def test_index_lists_tournaments_with_team_counts(self, league, season):
        page = page_text(league.get("/"))
        assert "Fall League" in page and "(6 teams)" in page

    def test_index_with_no_tournaments(self, league):
        assert "No tournaments yet." in page_text(league.get("/"))

    def test_create_a_tournament(self, league):
        response = league.post("/tournaments/new", {"name": "Spring League", "num_rounds": "6"})
        t = Tournament.query.one()
        assert (t.name, t.num_rounds) == ("Spring League", 6)
        assert "<h1>Spring League</h1>" in page_text(response)

    @pytest.mark.parametrize("form, message", [
        ({"name": " ", "num_rounds": "7"}, "Give the tournament a name."),
        ({"name": "X", "num_rounds": "0"}, "Rounds must be from 1 to 30."),
        ({"name": "X", "num_rounds": "seven"}, "Rounds must be from 1 to 30."),
    ])
    def test_invalid_tournament(self, league, form, message):
        assert flashed(league.post("/tournaments/new", form), message)
        assert Tournament.query.count() == 0


class TestTournamentDashboard:
    def test_links_to_each_area(self, league, season):
        page = page_text(league.get(f"/tournaments/{season.id}"))
        assert "6 teams" in page and "5 rounds" in page and "current round: 2" in page
        for path in ("settings", "pairings", "standings", "teams"):
            assert f'href="/tournaments/{season.id}/{path}"' in page

    def test_index_links_to_the_dashboard(self, league, season):
        assert f'href="/tournaments/{season.id}"' in page_text(league.get("/"))


class TestSettings:
    def url(self, t):
        return f"/tournaments/{t.id}/settings"

    def test_rename_and_add_rounds(self, league, season):
        response = league.post(self.url(season), {"name": "Winter League", "num_rounds": "7"})
        assert flashed(response, "Settings saved.")
        assert (season.name, season.num_rounds) == ("Winter League", 7)
        assert league.get(f"/tournaments/{season.id}/rounds/7").status_code == 200

    def test_rounds_cannot_drop_below_a_round_in_use(self, league, season):
        # Alpha 1 has a requested bye in round 4.
        response = league.post(self.url(season), {"name": "Fall League", "num_rounds": "3"})
        assert flashed(response, "Round 4 already has tables or byes, so the tournament needs at least 4 rounds.")
        assert season.num_rounds == 5
        league.post(self.url(season), {"name": "Fall League", "num_rounds": "4"})
        assert season.num_rounds == 4

    @pytest.mark.parametrize("form, message", [
        ({"name": "", "num_rounds": "5"}, "Give the tournament a name."),
        ({"name": "X", "num_rounds": "0"}, "Rounds must be from 1 to 30."),
    ])
    def test_invalid_settings(self, league, season, form, message):
        assert flashed(league.post(self.url(season), form), message)
        assert (season.name, season.num_rounds) == ("Fall League", 5)


class TestPairingsButton:
    def test_opens_the_round_being_played(self, league, season):
        response = league.get(f"/tournaments/{season.id}/pairings")
        assert response.request.path == f"/tournaments/{season.id}/rounds/2"

    def test_opens_the_latest_completed_round_when_nothing_is_in_progress(self, league):
        t = league.tournament(rounds=5)
        a, b = league.team(t, "Alpha"), league.team(t, "Bravo")
        league.pair(t, 1, [(a, b)])
        league.finish_round(t, 1)
        assert league.get(f"/tournaments/{t.id}/pairings").request.path == f"/tournaments/{t.id}/rounds/1"

    def test_opens_round_1_before_anything_is_paired(self, league):
        t = league.tournament()
        assert league.get(f"/tournaments/{t.id}/pairings").request.path == f"/tournaments/{t.id}/rounds/1"

    def test_round_page_switches_between_rounds(self, league, season):
        page = page_text(league.get(f"/tournaments/{season.id}/rounds/2"))
        assert f'<a href="/tournaments/{season.id}/rounds/1">1</a> (complete)' in page
        assert "<b>2</b> (paired)" in page
        assert f'<a href="/tournaments/{season.id}/rounds/5">5</a>' in page


class TestStandingsTabs:
    def test_standings_open_on_the_team_tab(self, league, season):
        response = league.get(f"/tournaments/{season.id}/standings")
        assert response.request.path == f"/tournaments/{season.id}/standings/team"
        page = page_text(response)
        assert "<b>Team</b>" in page and "Team standings" in page
        assert f'href="/tournaments/{season.id}/standings/individual"' in page
        assert f'href="/tournaments/{season.id}/standings/grand-prix"' in page
        for team in season.teams:
            assert f"/teams/{team.id}/history" in page


class TestWallchartPage:
    def test_tiebreak_column_and_sort_links(self, league, season):
        url = f"/tournaments/{season.id}/standings/team"
        page = page_text(league.get(url))
        assert "<th>Tiebreak</th>" in page and "Sort ties by tiebreak" in page
        page = page_text(league.get(f"{url}?sort=tiebreaks"))
        assert "Sort ties by rating" in page
        # Anything else falls back to the rating sort.
        assert "Sort ties by tiebreak" in page_text(league.get(f"{url}?sort=nonsense"))

    def test_standings_page_shows_the_wallchart(self, league, season):
        page = page_text(league.get(f"/tournaments/{season.id}/standings/team"))
        assert all(f"<th>R{n}</th>" in page for n in range(1, season.num_rounds + 1))
        assert "<b>W</b> 2.5-1.5" in page and "<b>L</b> 1.5-2.5" in page
        assert "H vs #" in page and "A vs #" in page
        assert "not played" in page          # round 2 is only partly entered
        assert "Full bye (+1)" in page       # the odd team out in round 1
        assert "Half bye (+0.5)" in page     # Alpha's requested bye in round 4

    def test_round_page_has_no_standings_table(self, league, season):
        page = page_text(league.get(f"/tournaments/{season.id}/rounds/2"))
        assert "Teams for manual pairings" not in page
        assert "(MP: " not in page            # pickers use the (#seed) Name (rating, MP) label

    def test_round_page_labels_teams_with_seed_rating_and_match_points(self, league, season):
        from app.rosters import seeded_teams
        from app.standings import team_standings
        mp = {row["team"].id: row["mp"] for row in team_standings(season, before_round=2)}
        page = page_text(league.get(f"/tournaments/{season.id}/rounds/2"))
        for s in seeded_teams(season.id):
            label = f"(#{s.number}) {s.team.name} ({s.avg_rating:.2f}, {mp.get(s.team.id, 0.0):.1f})"
            assert label in page, label
        first = league.round(season, 2).paired_matches[0]
        assert "Table 1: (#" in page and f"{first.home_team.name} (" in page


class TestTeamPages:
    def test_roster_page_links_to_history_and_edit(self, league, season):
        team = league.team_named(season, "Bravo 1")
        page = page_text(league.get(f"/tournaments/{season.id}/teams/{team.id}/roster"))
        assert f"/teams/{team.id}/history" in page and f"/teams/{team.id}/edit" in page
        assert f'href="/tournaments/{season.id}/teams"' in page
        assert "Bravo Sub (Substitute)" in page

    def test_history_shows_each_round(self, league, season):
        alpha = league.team_named(season, "Alpha 1")
        page = page_text(league.get(f"/tournaments/{season.id}/teams/{alpha.id}/history"))
        assert all(f"<td>{n}</td>" in page for n in range(1, 6))
        assert "Half-point bye" in page and "(requested)" in page

    def test_history_shows_late_join_byes(self, league, season):
        foxtrot = league.team_named(season, "Foxtrot 1")
        page = page_text(league.get(f"/tournaments/{season.id}/teams/{foxtrot.id}/history"))
        assert "(late join)" in page


class TestRoundPage:
    def test_unpaired_round_offers_create_and_generate(self, league):
        t = league.tournament()
        page = page_text(league.get(f"/tournaments/{t.id}/rounds/1"))
        assert "Create round 1" in page and "Generate suggested pairings" in page

    def test_paired_round_shows_tables_and_lineup_forms(self, league, season):
        page = page_text(league.get(f"/tournaments/{season.id}/rounds/2"))
        assert "Save pairings" in page and "Save table 1 lineup" in page and "Fill table" in page

    def test_unknown_action(self, league, season):
        assert flashed(league.round_action(season, 2, "explode"), "Unknown round action.")


class TestTeamsPage:
    def test_lists_teams_in_seed_order_with_their_byes(self, league, season):
        page = page_text(league.get(f"/tournaments/{season.id}/teams"))
        assert "Teams and byes" in page and "Add team" in page
        assert "R4 half" in page                     # Alpha's requested bye
        for team in season.teams:
            assert f"/teams/{team.id}/roster" in page and f"/teams/{team.id}/edit" in page

    def test_adding_a_team_returns_to_the_teams_page(self, league):
        t = league.tournament()
        response = league.post_team(t, "Golf")
        assert response.request.path == f"/tournaments/{t.id}/teams"
        assert flashed(response, "Added Golf 1 with 4 core players.")


class TestIndividualStandings:
    def url(self, t, board=None):
        return f"/tournaments/{t.id}/standings/individual" + (f"?board={board}" if board else "")

    def test_one_board_at_a_time_with_a_board_switcher(self, league, season):
        page = page_text(league.get(self.url(season)))
        assert "Board 1 standings" in page and "<b>1</b>" in page
        assert all(f'href="{self.url(season, b)}"' in page for b in (2, 3, 4))
        assert "Player 1" in page
        page = page_text(league.get(self.url(season, 3)))
        assert "Board 3 standings" in page and "Player 3" in page

    def test_a_player_is_listed_on_their_highest_numbered_board(self, league):
        t = league.tournament()
        a, b = league.team(t, "Alpha"), league.team(t, "Bravo")
        league.pair(t, 1, [(a, b)])
        league.finish_round(t, 1)
        league.pair(t, 2, [(b, a)])
        match = league.match_of(t, 2, a)
        away = [p.id for p in a.core_players]
        away[0], away[3] = away[3], away[0]          # Alpha's board-1 player moves to board 4
        league.lineup(match, ["0-1"] * 4, away=away)
        board_1 = page_text(league.get(self.url(t, 1)))
        board_4 = page_text(league.get(self.url(t, 4)))
        assert "Alpha 1 B1" not in board_1 and "Alpha 1 B1" in board_4

    def test_unknown_board_shows_board_1(self, league, season):
        assert "Board 1 standings" in page_text(league.get(self.url(season, 9)))

    def test_empty_tournament_shows_no_games(self, league):
        t = league.tournament()
        assert "No games yet." in page_text(league.get(self.url(t, 2)))


class TestQueryCounts:
    """Pages load their data in a fixed number of queries, however many teams,
    players and rounds there are (no query per team or per game)."""

    @staticmethod
    def count_queries(league, url):
        from sqlalchemy import event

        from app import db
        counter = {"n": 0}

        def count(*_):
            counter["n"] += 1

        db.session.expire_all()                     # count from a cold start every time
        event.listen(db.engine, "before_cursor_execute", count)
        try:
            assert league.get(url).status_code == 200
        finally:
            event.remove(db.engine, "before_cursor_execute", count)
        return counter["n"]

    @pytest.mark.parametrize("page, budget", [
        ("", 8), ("/standings/team", 10), ("/standings/individual", 5), ("/standings/grand-prix", 6),
        ("/teams", 15), ("/rounds/2", 25),
    ])
    def test_page_stays_within_its_query_budget(self, league, season, page, budget):
        assert self.count_queries(league, f"/tournaments/{season.id}{page}") <= budget

    def test_more_teams_do_not_mean_more_queries(self, league, season):
        url = f"/tournaments/{season.id}/standings/team"
        before = self.count_queries(league, url)
        for school in ("Golf", "Hotel", "India", "Juliet"):
            league.post_team(season, school)
        assert self.count_queries(league, url) == before


class TestTournamentLimits:
    def test_rounds_from_1_to_30(self, league):
        assert flashed(league.post("/tournaments/new", {"name": "X", "num_rounds": "31"}),
                       "Rounds must be from 1 to 30.")
        assert Tournament.query.count() == 0
        league.post("/tournaments/new", {"name": "X", "num_rounds": "30"})
        assert Tournament.query.one().num_rounds == 30

    def test_settings_cannot_go_past_30_rounds(self, league):
        t = league.tournament(rounds=7)
        response = league.post(f"/tournaments/{t.id}/settings", {"name": "X", "num_rounds": "100000"})
        assert flashed(response, "Rounds must be from 1 to 30.")
        assert t.num_rounds == 7

    def test_tournament_name_at_most_160_characters(self, league):
        response = league.post("/tournaments/new", {"name": "N" * 161, "num_rounds": "7"})
        assert flashed(response, "Tournament name is too long: use at most 160 characters.")
        assert Tournament.query.count() == 0
