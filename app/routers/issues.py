from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from ..deps import DB, Admin, CurrentUser, Writer
from ..models import ActivityEvent, Comment, Issue, IssueStatus, Label, Priority, Role, Team, User
from ..schemas import (
    ActivityOut,
    AssignRequest,
    CommentCreate,
    CommentOut,
    IssueCreate,
    IssueList,
    IssueOut,
    IssueUpdate,
)

router = APIRouter(prefix="/issues", tags=["issues"])
UNPROCESSABLE = 422

PRIORITY_RANK = case(
    {Priority.low: 0, Priority.medium: 1, Priority.high: 2, Priority.critical: 3},
    value=Issue.priority,
)
SORTS = {
    "created_at": (Issue.created_at.asc(),),
    "-created_at": (Issue.created_at.desc(),),
    "updated_at": (Issue.updated_at.asc(),),
    "-updated_at": (Issue.updated_at.desc(),),
    "priority": (PRIORITY_RANK.asc(),),
    "-priority": (PRIORITY_RANK.desc(),),
}


# ---------- helpers ----------


def _get_issue(db: Session, issue_id: int) -> Issue:
    issue = db.get(Issue, issue_id)
    if issue is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Issue {issue_id} not found")
    return issue


def _get_team(db: Session, team_id: int | None) -> Team | None:
    if team_id is None:
        return None
    team = db.get(Team, team_id)
    if team is None:
        raise HTTPException(UNPROCESSABLE, f"Team {team_id} does not exist")
    return team


def _check_assignee(db: Session, assignee_id: int | None, team: Team | None) -> User | None:
    """An assignee must exist, be allowed to work issues, and belong to the issue's team."""
    if assignee_id is None:
        return None
    user = db.get(User, assignee_id)
    if user is None:
        raise HTTPException(UNPROCESSABLE, f"User {assignee_id} does not exist")
    if user.role == Role.viewer:
        raise HTTPException(UNPROCESSABLE, "Viewers cannot be assigned issues")
    if team is not None and user not in team.members:
        raise HTTPException(
            UNPROCESSABLE,
            f"{user.username} is not a member of team '{team.name}'",
        )
    return user


def _labels(db: Session, names: list[str]) -> list[Label]:
    existing = {label.name: label for label in db.scalars(select(Label).where(Label.name.in_(names)))}
    result = []
    for name in names:
        label = existing.get(name)
        if label is None:
            label = Label(name=name)
            db.add(label)
        result.append(label)
    return result


def _record(db: Session, issue: Issue, actor: User, action: str, detail: str | None = None) -> None:
    db.add(ActivityEvent(issue=issue, actor=actor, action=action, detail=detail))


def _name(user: User | None) -> str:
    return user.username if user else "nobody"


def _plain(value) -> str:
    return str(getattr(value, "value", value))


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# ---------- issues ----------


@router.post("", response_model=IssueOut, status_code=status.HTTP_201_CREATED)
def create_issue(payload: IssueCreate, db: DB, user: Writer) -> Issue:
    team = _get_team(db, payload.team_id)
    assignee = _check_assignee(db, payload.assignee_id, team)
    issue = Issue(
        title=payload.title,
        description=payload.description,
        priority=payload.priority,
        team=team,
        reporter=user,
        assignee=assignee,
        labels=_labels(db, payload.labels),
    )
    db.add(issue)
    _record(db, issue, user, "created")
    if assignee:
        _record(db, issue, user, "assigned", f"nobody -> {assignee.username}")
    db.commit()
    db.refresh(issue)
    return issue


@router.get("", response_model=IssueList)
def list_issues(
    db: DB,
    _: CurrentUser,
    q: str | None = Query(None, description="Search in title and description"),
    status_: IssueStatus | None = Query(None, alias="status"),
    priority: Priority | None = None,
    assignee_id: int | None = None,
    unassigned: bool = False,
    team_id: int | None = None,
    label: str | None = None,
    sort: Literal["created_at", "-created_at", "updated_at", "-updated_at", "priority", "-priority"] = "-created_at",
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> IssueList:
    stmt = select(Issue)
    if q:
        pattern = f"%{_escape_like(q.strip())}%"
        stmt = stmt.where(or_(Issue.title.ilike(pattern, escape="\\"), Issue.description.ilike(pattern, escape="\\")))
    if status_:
        stmt = stmt.where(Issue.status == status_)
    if priority:
        stmt = stmt.where(Issue.priority == priority)
    if assignee_id is not None:
        stmt = stmt.where(Issue.assignee_id == assignee_id)
    if unassigned:
        stmt = stmt.where(Issue.assignee_id.is_(None))
    if team_id is not None:
        stmt = stmt.where(Issue.team_id == team_id)
    if label:
        stmt = stmt.where(Issue.labels.any(Label.name == label.strip().lower()))

    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    items = db.scalars(stmt.order_by(*SORTS[sort], Issue.id.desc()).limit(limit).offset(offset)).unique()
    return IssueList(total=total, limit=limit, offset=offset, items=list(items))


@router.get("/{issue_id}", response_model=IssueOut)
def get_issue(issue_id: int, db: DB, _: CurrentUser) -> Issue:
    return _get_issue(db, issue_id)


@router.patch("/{issue_id}", response_model=IssueOut)
def update_issue(issue_id: int, payload: IssueUpdate, db: DB, user: Writer) -> Issue:
    issue = _get_issue(db, issue_id)
    changes = payload.model_dump(exclude_unset=True)

    for field in ("title", "status", "priority"):
        new = changes.get(field)
        if new is not None and new != getattr(issue, field):
            old = getattr(issue, field)
            setattr(issue, field, new)
            _record(db, issue, user, f"{field}_changed", f"{_plain(old)} -> {_plain(new)}")

    if changes.get("description") is not None and changes["description"] != issue.description:
        issue.description = changes["description"]
        _record(db, issue, user, "description_changed")

    if "team_id" in changes and changes["team_id"] != issue.team_id:
        team = _get_team(db, changes["team_id"])
        reassigning = "assignee_id" in changes
        if not reassigning and issue.assignee and team and issue.assignee not in team.members:
            raise HTTPException(
                UNPROCESSABLE,
                f"{issue.assignee.username} is not on team '{team.name}'. Reassign the issue in the same request.",
            )
        old_name = issue.team.name if issue.team else "none"
        _record(db, issue, user, "team_changed", f"{old_name} -> {team.name if team else 'none'}")
        issue.team = team

    if "assignee_id" in changes and changes["assignee_id"] != issue.assignee_id:
        assignee = _check_assignee(db, changes["assignee_id"], issue.team)
        _record(db, issue, user, "assigned", f"{_name(issue.assignee)} -> {_name(assignee)}")
        issue.assignee = assignee

    if changes.get("labels") is not None:
        old = sorted(label.name for label in issue.labels)
        if old != sorted(changes["labels"]):
            issue.labels = _labels(db, changes["labels"])
            _record(db, issue, user, "labels_changed", f"{old} -> {sorted(changes['labels'])}")

    db.commit()
    db.refresh(issue)
    return issue


@router.post("/{issue_id}/assign", response_model=IssueOut)
def assign_issue(issue_id: int, payload: AssignRequest, db: DB, user: Writer) -> Issue:
    issue = _get_issue(db, issue_id)
    if payload.assignee_id != issue.assignee_id:
        assignee = _check_assignee(db, payload.assignee_id, issue.team)
        _record(db, issue, user, "assigned", f"{_name(issue.assignee)} -> {_name(assignee)}")
        issue.assignee = assignee
        db.commit()
        db.refresh(issue)
    return issue


@router.delete("/{issue_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_issue(issue_id: int, db: DB, _: Admin) -> Response:
    db.delete(_get_issue(db, issue_id))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- comments and history ----------


@router.post("/{issue_id}/comments", response_model=CommentOut, status_code=status.HTTP_201_CREATED)
def add_comment(issue_id: int, payload: CommentCreate, db: DB, user: Writer) -> Comment:
    issue = _get_issue(db, issue_id)
    comment = Comment(issue=issue, author=user, body=payload.body)
    db.add(comment)
    _record(db, issue, user, "commented", payload.body[:120])
    db.commit()
    db.refresh(comment)
    return comment


@router.get("/{issue_id}/comments", response_model=list[CommentOut])
def list_comments(issue_id: int, db: DB, _: CurrentUser) -> list[Comment]:
    _get_issue(db, issue_id)
    return list(db.scalars(select(Comment).where(Comment.issue_id == issue_id).order_by(Comment.id)))


@router.get("/{issue_id}/activity", response_model=list[ActivityOut])
def activity(issue_id: int, db: DB, _: CurrentUser) -> list[ActivityEvent]:
    _get_issue(db, issue_id)
    stmt = select(ActivityEvent).where(ActivityEvent.issue_id == issue_id).order_by(ActivityEvent.id)
    return list(db.scalars(stmt))
