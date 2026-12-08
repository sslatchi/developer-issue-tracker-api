from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from .models import IssueStatus, Priority, Role


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- users and auth ----------


class UserCreate(BaseModel):
    email: EmailStr
    username: str = Field(min_length=3, max_length=50, pattern=r"^[a-zA-Z0-9_.-]+$")
    password: str = Field(min_length=8, max_length=128)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    role: Role


class UserOut(ORMModel):
    id: int
    email: EmailStr
    username: str
    role: Role
    created_at: datetime


class UserBrief(ORMModel):
    id: int
    username: str


class RoleUpdate(BaseModel):
    role: Role


# ---------- teams ----------


class TeamCreate(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    description: str = ""


class TeamOut(ORMModel):
    id: int
    name: str
    description: str
    members: list[UserBrief]


class TeamMemberAdd(BaseModel):
    user_id: int


# ---------- issues ----------


def _clean_labels(labels: list[str]) -> list[str]:
    cleaned = []
    for raw in labels:
        name = raw.strip().lower()
        if not name:
            continue
        if len(name) > 30:
            raise ValueError("labels must be 30 characters or fewer")
        if name not in cleaned:
            cleaned.append(name)
    return cleaned


class IssueCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = ""
    priority: Priority = Priority.medium
    team_id: int | None = None
    assignee_id: int | None = None
    labels: list[str] = []

    @field_validator("title")
    @classmethod
    def strip_title(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("title cannot be blank")
        return v

    @field_validator("labels")
    @classmethod
    def clean_labels(cls, v: list[str]) -> list[str]:
        return _clean_labels(v)


class IssueUpdate(BaseModel):
    """Every field is optional; only the fields sent are changed."""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    status: IssueStatus | None = None
    priority: Priority | None = None
    team_id: int | None = None
    assignee_id: int | None = None
    labels: list[str] | None = None

    @field_validator("labels")
    @classmethod
    def clean_labels(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else _clean_labels(v)


class AssignRequest(BaseModel):
    assignee_id: int | None


class IssueOut(ORMModel):
    id: int
    title: str
    description: str
    status: IssueStatus
    priority: Priority
    team_id: int | None
    reporter: UserBrief
    assignee: UserBrief | None
    labels: list[str]
    created_at: datetime
    updated_at: datetime

    @field_validator("labels", mode="before")
    @classmethod
    def label_names(cls, v):
        return [getattr(label, "name", label) for label in v]


class IssueList(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[IssueOut]


class CommentCreate(BaseModel):
    body: str = Field(min_length=1, max_length=5000)


class CommentOut(ORMModel):
    id: int
    body: str
    author: UserBrief
    created_at: datetime


class ActivityOut(ORMModel):
    id: int
    action: str
    detail: str | None
    actor: UserBrief
    created_at: datetime
