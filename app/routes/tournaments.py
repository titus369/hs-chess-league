"""Tournament list, new tournament, the tournament dashboard and its settings."""
from flask import flash, redirect, render_template, request, url_for

from ..models import Tournament
from ..tournaments import create_tournament, current_round_number, last_used_round, update_settings
from . import bp, saving, tournament_or_404


@bp.get("/")
def index():
    tournaments = Tournament.query.order_by(Tournament.created_at.desc()).all()
    return render_template("index.html", tournaments=tournaments)


@bp.route("/tournaments/new", methods=["GET", "POST"])
def tournament_new():
    if request.method == "POST":
        with saving():
            t = create_tournament(request.form.get("name"), request.form.get("num_rounds", 7))
            return redirect(url_for("main.tournament", tournament_id=t.id))
    return render_template("tournament_new.html")


@bp.get("/tournaments/<int:tournament_id>")
def tournament(tournament_id):
    t = tournament_or_404(tournament_id)
    return render_template("tournament.html", t=t, current_round=current_round_number(t))


@bp.route("/tournaments/<int:tournament_id>/settings", methods=["GET", "POST"])
def settings(tournament_id):
    t = tournament_or_404(tournament_id)
    if request.method == "POST":
        with saving():
            update_settings(t, request.form.get("name"), request.form.get("num_rounds"))
            flash("Settings saved.")
            return redirect(url_for("main.tournament", tournament_id=t.id))
        return redirect(url_for("main.settings", tournament_id=t.id))
    return render_template("settings.html", t=t, min_rounds=max(1, last_used_round(t)))
