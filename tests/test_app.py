"""App factory, database setup, and the hand-written schema migration."""
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError

import app as app_package
from app import _migrate_match_team_columns, create_app, db
from app.models import Team


def test_create_app_requires_secret_key(monkeypatch):
    monkeypatch.setattr(app_package, "load_dotenv", lambda *args, **kwargs: None)
    monkeypatch.delenv("SECRET_KEY", raising=False)
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        create_app({"SQLALCHEMY_DATABASE_URI": "sqlite://"})


def test_test_config_overrides_database(app):
    assert app.config["SQLALCHEMY_DATABASE_URI"] == "sqlite://"
    assert app.config["TESTING"] is True


def test_tables_are_created(app):
    tables = set(db.inspect(db.engine).get_table_names())
    assert {"tournament", "school", "team", "player", "roster_entry", "round", "match", "game", "bye"} <= tables


def test_sqlite_foreign_keys_are_enforced(app):
    assert db.session.execute(text("PRAGMA foreign_keys")).scalar() == 1
    db.session.add(Team(tournament_id=999, school_id=999, team_number=1))
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()


def _old_schema_engine(path):
    engine = create_engine(f"sqlite:///{path}")
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE round (id INTEGER PRIMARY KEY)")
        connection.exec_driver_sql("CREATE TABLE team (id INTEGER PRIMARY KEY)")
        connection.exec_driver_sql("""
            CREATE TABLE "match" (
                id INTEGER NOT NULL PRIMARY KEY,
                round_id INTEGER NOT NULL REFERENCES round (id),
                table_number INTEGER NOT NULL,
                home_team_id INTEGER NOT NULL REFERENCES team (id),
                away_team_id INTEGER NOT NULL REFERENCES team (id)
            )""")
        connection.exec_driver_sql("INSERT INTO round (id) VALUES (1)")
        connection.exec_driver_sql("INSERT INTO team (id) VALUES (1), (2)")
        connection.exec_driver_sql('INSERT INTO "match" VALUES (1, 1, 1, 1, 2)')
    return engine


def _notnull(engine):
    with engine.connect() as connection:
        rows = connection.exec_driver_sql('PRAGMA table_info("match")').mappings().all()
    return {row["name"]: bool(row["notnull"]) for row in rows}


def test_migration_makes_match_teams_nullable_and_keeps_rows(tmp_path):
    engine = _old_schema_engine(tmp_path / "old.db")
    assert _notnull(engine)["home_team_id"]

    _migrate_match_team_columns(engine)

    notnull = _notnull(engine)
    assert not notnull["home_team_id"] and not notnull["away_team_id"]
    with engine.connect() as connection:
        assert connection.exec_driver_sql('SELECT * FROM "match"').all() == [(1, 1, 1, 1, 2)]
    engine.dispose()


def test_migration_is_a_no_op_when_already_migrated(tmp_path):
    engine = _old_schema_engine(tmp_path / "old.db")
    _migrate_match_team_columns(engine)
    _migrate_match_team_columns(engine)
    assert not _notnull(engine)["home_team_id"]
    engine.dispose()


def test_migration_skips_a_database_without_a_match_table(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'empty.db'}")
    _migrate_match_team_columns(engine)
    assert _notnull(engine) == {}
    engine.dispose()


class TestDebugMode:
    def test_debug_is_off_unless_flask_debug_is_set(self, monkeypatch):
        monkeypatch.setattr(app_package, "load_dotenv", lambda *args, **kwargs: None)
        monkeypatch.delenv("FLASK_DEBUG", raising=False)
        assert create_app({"SQLALCHEMY_DATABASE_URI": "sqlite://", "SECRET_KEY": "x"}).debug is False

    def test_flask_debug_1_turns_it_on(self, monkeypatch):
        monkeypatch.setattr(app_package, "load_dotenv", lambda *args, **kwargs: None)
        monkeypatch.setenv("FLASK_DEBUG", "1")
        assert create_app({"SQLALCHEMY_DATABASE_URI": "sqlite://", "SECRET_KEY": "x"}).debug is True

    def test_run_py_does_not_force_debug(self):
        source = (Path(__file__).resolve().parent.parent / "run.py").read_text(encoding="utf-8")
        assert "app.run()" in source and "debug=True" not in source.replace(" ", "")


def test_crash_shows_a_plain_message_without_code(monkeypatch):
    monkeypatch.setattr(app_package, "load_dotenv", lambda *args, **kwargs: None)
    monkeypatch.delenv("FLASK_DEBUG", raising=False)
    crashing = create_app({"SQLALCHEMY_DATABASE_URI": "sqlite://", "SECRET_KEY": "x"})

    @crashing.get("/boom")
    def boom():
        raise RuntimeError("secret internal detail")

    response = crashing.test_client().get("/boom")
    page = response.get_data(as_text=True)
    assert response.status_code == 500
    assert "Something went wrong" in page and "check whether your change appears" in page
    assert "secret internal detail" not in page and "Traceback" not in page
