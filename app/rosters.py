from dataclasses import dataclass

from sqlalchemy.orm import joinedload, selectinload

from .models import (
    BOARDS,
    RosterEntry,
    Team,
)

CORE_SIZE = BOARDS

@dataclass(frozen=True)
class TeamSeed:
    number: int
    team: Team
    avg_rating: float
    core_count: int

    @property
    def is_complete(self):
        return self.core_count == CORE_SIZE

def load_teams(tournament_id):
    """A tournament's teams with school, roster and players loaded in a few
    queries, so ratings and names can be read without one query per player."""
    return (
        Team.query.filter_by(tournament_id=tournament_id)
        .options(joinedload(Team.school), selectinload(Team.roster).joinedload(RosterEntry.player))
        .order_by(Team.id)
        .all()
    )

def seeded_teams(tournament_id):
    teams = load_teams(tournament_id)

    teams.sort(key=lambda t: (-t.avg_rating, t.team_number, t.id))
    return [TeamSeed(number=i, team=t, avg_rating=t.avg_rating, core_count=len(t.core_players)) for i, t in enumerate(teams, start=1)]

@dataclass(frozen=True)
class RosterLine:
    player_id: int
    name: str
    lichess_username: str
    rating: int | None
    is_core: bool
    core_team:str | None

@dataclass(frozen=True)
class TeamRoster:
    number: int
    team_id: int
    team_name: str
    avg_rating: float
    core_count: int
    players: tuple

def roster_report(tournament_id):
    seeds = seeded_teams(tournament_id)

    core_of = {
        e.player_id: s.team.name
        for s in seeds
        for e in s.team.roster
        if e.is_core
    }

    report = []
    for s in seeds:
        lines=tuple(
                RosterLine(player_id=e.player.id,
                            name=e.player.name,
                            lichess_username=e.player.lichess_username,
                            rating=e.player.rating,
                            is_core=e.is_core,
                            core_team=core_of.get(e.player_id),
                        )
                for e in s.team.roster)

        report.append(
            TeamRoster(
                number=s.number,
                team_id=s.team.id,
                team_name=s.team.name,
                avg_rating=s.avg_rating,
                core_count=s.core_count,
                players=lines,
            )
        )

    return report
