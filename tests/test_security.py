"""CSRF protection: every form that changes data must carry the page's
csrf_token, so another website can't submit league forms through the
director's browser. conftest.py turns the check off for the other tests;
these tests turn it back on."""
import re
from pathlib import Path

import pytest

from app import db
from app.models import Tournament

TEMPLATES = Path(__file__).resolve().parent.parent / "app" / "templates"
TOKEN_FIELD = re.compile(r'name="csrf_token" value="([^"]+)"')
REFUSED = "This form expired or came from another site. Nothing was saved."


@pytest.fixture
def csrf_on(app):
    app.config["WTF_CSRF_ENABLED"] = True


def page_token(client, url):
    response = client.get(url)
    assert response.status_code == 200
    match = TOKEN_FIELD.search(response.get_data(as_text=True))
    assert match, f"no csrf_token on {url}"
    return match.group(1)


class TestCsrfCheck:
    def test_post_without_token_is_refused_and_saves_nothing(self, client, csrf_on):
        response = client.post("/tournaments/new", data={"name": "Forged", "num_rounds": "5"})
        assert response.status_code == 400
        assert REFUSED in response.get_data(as_text=True)
        assert Tournament.query.count() == 0

    def test_post_with_wrong_token_is_refused(self, client, csrf_on):
        page_token(client, "/tournaments/new")
        response = client.post("/tournaments/new",
                               data={"name": "Forged", "num_rounds": "5", "csrf_token": "guess"})
        assert response.status_code == 400
        assert Tournament.query.count() == 0

    def test_post_with_page_token_is_saved(self, client, csrf_on):
        token = page_token(client, "/tournaments/new")
        response = client.post("/tournaments/new",
                               data={"name": "Real", "num_rounds": "5", "csrf_token": token})
        assert response.status_code == 302
        assert [t.name for t in Tournament.query.all()] == ["Real"]

    def test_forged_clear_round_leaves_pairings_in_place(self, league, client, csrf_on):
        t = league.tournament()
        a, b = league.team(t, "Alpha"), league.team(t, "Bravo")
        league.pair(t, 1, [(a, b)])
        response = client.post(f"/tournaments/{t.id}/rounds/1", data={"action": "clear"})
        assert response.status_code == 400
        db.session.expire_all()
        match = league.round(t, 1).matches[0]
        assert (match.home_team_id, match.away_team_id) == (a.id, b.id)

    def test_round_page_token_works_for_its_forms(self, league, client, csrf_on):
        t = league.tournament()
        a, b = league.team(t, "Alpha"), league.team(t, "Bravo")
        league.pair(t, 1, [(a, b)])
        token = page_token(client, f"/tournaments/{t.id}/rounds/1")
        response = client.post(f"/tournaments/{t.id}/rounds/1",
                               data={"action": "clear", "csrf_token": token})
        assert response.status_code == 302
        db.session.expire_all()
        assert league.round(t, 1).matches[0].home_team_id is None

    def test_tokens_do_not_expire_during_a_session(self, app):
        assert app.config["WTF_CSRF_TIME_LIMIT"] is None


class TestEveryFormHasToken:
    def test_every_post_form_in_the_templates_carries_the_token(self):
        forms = []
        for path in sorted(TEMPLATES.glob("*.html")):
            text = path.read_text(encoding="utf-8")
            for form in re.findall(r"<form\b.*?</form>", text, flags=re.S | re.I):
                if 'method="post"' not in form.lower():
                    continue  # GET forms only read pages and need no token
                forms.append(form)
                assert "csrf_token()" in form, f"{path.name}: form without csrf_token:\n{form[:200]}"
        assert len(forms) == 16


class TestRequestSize:
    def test_requests_over_1_mb_are_refused(self, client):
        response = client.post("/tournaments/new", data={"name": "N" * (1024 * 1024 + 1), "num_rounds": "7"})
        assert response.status_code == 413
        assert Tournament.query.count() == 0
