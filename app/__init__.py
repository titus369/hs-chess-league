import os
import sqlite3
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, render_template
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFError, CSRFProtect
from sqlalchemy import event
from sqlalchemy.engine import Engine

db = SQLAlchemy()
# Every POST must carry the form's csrf_token, so another website can't submit
# league forms through the director's browser.
csrf = CSRFProtect()

def _migrate_match_team_columns(engine):
    if engine.dialect.name != "sqlite":
        return

    with engine.connect() as connection:
        columns = connection.exec_driver_sql('PRAGMA table_info("match")').mappings().all()
        if not columns:
            return

        nullable = {column["name"]: not column["notnull"] for column in columns}
        if nullable.get("home_team_id") and nullable.get("away_team_id"):
            return

        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        connection.commit()
        try:
            connection.exec_driver_sql("BEGIN")
            connection.exec_driver_sql(
                """
                CREATE TABLE match_new (
                    id INTEGER NOT NULL,
                    round_id INTEGER NOT NULL,
                    table_number INTEGER NOT NULL,
                    home_team_id INTEGER,
                    away_team_id INTEGER,
                    PRIMARY KEY (id),
                    UNIQUE (round_id, table_number),
                    UNIQUE (round_id, home_team_id),
                    UNIQUE (round_id, away_team_id),
                    CHECK (home_team_id != away_team_id),
                    FOREIGN KEY(round_id) REFERENCES round (id),
                    FOREIGN KEY(home_team_id) REFERENCES team (id),
                    FOREIGN KEY(away_team_id) REFERENCES team (id)
                )
                """
            )
            connection.exec_driver_sql(
                """
                INSERT INTO match_new (
                    id, round_id, table_number, home_team_id, away_team_id
                )
                SELECT id, round_id, table_number, home_team_id, away_team_id
                FROM "match"
                """
            )
            connection.exec_driver_sql('DROP TABLE "match"')
            connection.exec_driver_sql("ALTER TABLE match_new RENAME TO match")
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.commit()

def _migrate_grand_prix_kinds(engine):
    """Let an existing database accept the "midseason" arena kind: SQLite can't
    change a CHECK rule in place, so the table is rebuilt with the same rows."""
    if engine.dialect.name != "sqlite":
        return

    with engine.connect() as connection:
        row = connection.exec_driver_sql(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'grand_prix_event'"
        ).first()
        if row is None or "'midseason'" in row[0]:
            return
        new_sql = row[0].replace("CREATE TABLE grand_prix_event", "CREATE TABLE grand_prix_event_new", 1)
        new_sql = new_sql.replace("'weekly', 'kickoff'", "'weekly', 'kickoff', 'midseason'")

        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        connection.commit()
        try:
            connection.exec_driver_sql("BEGIN")
            connection.exec_driver_sql(new_sql)
            connection.exec_driver_sql("INSERT INTO grand_prix_event_new SELECT * FROM grand_prix_event")
            connection.exec_driver_sql("DROP TABLE grand_prix_event")
            connection.exec_driver_sql("ALTER TABLE grand_prix_event_new RENAME TO grand_prix_event")
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.commit()

@event.listens_for(Engine, "connect")
def _enable_sqlite_foreign_keys(dbapi_connection, connection_record):
    if isinstance(dbapi_connection, sqlite3.Connection):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

def create_app(test_config=None):
    """Build the app. `test_config` overrides settings (the tests use it for an
    in-memory database), applied before the database is set up."""
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")

    app = Flask(__name__, instance_relative_config=True)
    app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///league.db"
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY")
    # Tokens last for the browser session instead of 1 hour, so a page left
    # open during a match night can still be saved.
    app.config["WTF_CSRF_TIME_LIMIT"] = None
    # No league form comes close to 1 MB; larger requests are refused (413).
    app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024
    if test_config:
        app.config.update(test_config)
    if not app.config["SECRET_KEY"]:
        raise RuntimeError("SECRET_KEY must be set in the environment or .env file")

    os.makedirs(app.instance_path, exist_ok = True)
    db.init_app(app)
    csrf.init_app(app)

    @app.errorhandler(CSRFError)
    def csrf_error(error):
        return render_template("csrf_error.html"), 400

    @app.errorhandler(500)
    def server_error(error):
        # Flask has already logged the full error to the terminal.
        return render_template("error.html"), 500

    from . import models  # noqa: F401  (registers the models with SQLAlchemy)
    from .routes import bp

    app.register_blueprint(bp)
    with app.app_context():
        db.create_all()
        _migrate_match_team_columns(db.engine)
        _migrate_grand_prix_kinds(db.engine)

    return app
