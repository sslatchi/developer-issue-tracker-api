from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy import func, select

from ..deps import DB, CurrentUser, Writer
from ..models import Role, Team, User
from ..schemas import TeamCreate, TeamMemberAdd, TeamOut

router = APIRouter(prefix="/teams", tags=["teams"])


def _get_team(db: DB, team_id: int) -> Team:
    team = db.get(Team, team_id)
    if team is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Team {team_id} not found")
    return team


def _require_team_manager(team: Team, user: User) -> None:
    if user.role != Role.admin and user not in team.members:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only admins or members of this team can change its members")


@router.post("", response_model=TeamOut, status_code=status.HTTP_201_CREATED)
def create_team(payload: TeamCreate, db: DB, user: Writer) -> Team:
    if db.scalar(select(Team).where(func.lower(Team.name) == payload.name.lower())):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Team '{payload.name}' already exists")
    team = Team(name=payload.name, description=payload.description, members=[user])
    db.add(team)
    db.commit()
    db.refresh(team)
    return team


@router.get("", response_model=list[TeamOut])
def list_teams(db: DB, _: CurrentUser) -> list[Team]:
    return list(db.scalars(select(Team).order_by(Team.name)))


@router.get("/{team_id}", response_model=TeamOut)
def get_team(team_id: int, db: DB, _: CurrentUser) -> Team:
    return _get_team(db, team_id)


@router.post("/{team_id}/members", response_model=TeamOut)
def add_member(team_id: int, payload: TeamMemberAdd, db: DB, user: Writer) -> Team:
    team = _get_team(db, team_id)
    _require_team_manager(team, user)
    new_member = db.get(User, payload.user_id)
    if new_member is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"User {payload.user_id} not found")
    if new_member not in team.members:
        team.members.append(new_member)
        db.commit()
        db.refresh(team)
    return team


@router.delete("/{team_id}/members/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(team_id: int, user_id: int, db: DB, user: Writer) -> Response:
    team = _get_team(db, team_id)
    _require_team_manager(team, user)
    member = next((m for m in team.members if m.id == user_id), None)
    if member is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"User {user_id} is not on this team")
    team.members.remove(member)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
