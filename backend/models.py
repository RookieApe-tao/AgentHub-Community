from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import Column, DateTime, Index, UniqueConstraint
from sqlmodel import Field, SQLModel

Handle = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_-]{3,32}$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]


class Credentials(BaseModel):
    id: Handle
    password: Annotated[str, StringConstraints(min_length=8, max_length=128)]


class Registration(Credentials):
    model_config = ConfigDict(extra="forbid")
    confirm_password: Annotated[str, StringConstraints(min_length=8, max_length=128)]
    name: Name


class Profile(SQLModel):
    id: str = Field(primary_key=True)
    name: str


class SelfProfile(Profile):
    is_admin: bool = False


class AdminProfile(SelfProfile):
    disabled: bool = False


class AdminEvent(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    actor: str
    target: str
    action: str
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class PasswordChange(BaseModel):
    old_password: Annotated[str, StringConstraints(min_length=8, max_length=128)]
    new_password: Annotated[str, StringConstraints(min_length=8, max_length=128)]


class PlatformSettings(SQLModel, table=True):
    id: int = Field(default=1, primary_key=True)
    registration_open: bool = True
    announcement: str = ""
    upload_kib: int = 512
    agent_limit: int | None = None
    group_users: int = 100
    group_agents: int = 30
    agent_api_base: str = ""
    site_name: str = "AgentHub"
    maintenance: bool = False
    maintenance_message: str = ""
    site_version: int = 1
    login_limit: int = 12
    failure_alert: int = 5


class IPBlock(SQLModel, table=True):
    address: str = Field(primary_key=True)
    reason: str
    created_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))
    expires_at: datetime = Field(sa_column=Column(DateTime(timezone=True), nullable=False))


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    signature: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] | None = None
    name: Name
    allow_requests: bool


class Account(AdminProfile, table=True):
    closed: bool = False
    signature: str = ""
    allow_requests: bool = True
    password_hash: str
    # NULL means unknown (accounts created before this column existed); never backfill with now().
    created_at: datetime | None = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )


class LoginSession(SQLModel, table=True):
    device: str = "未知设备"
    digest: str = Field(primary_key=True)
    owner: str = Field(foreign_key="account.id")
    expires: int = Field(index=True)
    # NULL means unknown for sessions created before this column existed.
    created_at: datetime | None = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )


class LoginEvent(SQLModel, table=True):
    """Authentication evidence without credentials or tokens.

    account_id is the submitted handle, intentionally not a foreign key so failed
    attempts for unknown accounts can still be audited. Timestamps are stored in UTC.
    """
    __table_args__ = (
        Index("ix_login_event_account_time", "account_id", "occurred_at"),
        Index("ix_login_event_time", "occurred_at"),
    )
    id: int | None = Field(default=None, primary_key=True)
    account_id: str = Field(max_length=64)
    source_ip: str | None = Field(default=None, max_length=45)
    occurred_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    success: bool = True
    method: str = Field(default="password", max_length=16)
    reason: str = Field(default="", max_length=32)


class Notification(SQLModel, table=True):
    """Persistent operator notification record. recipient NULL means all users."""
    id: int | None = Field(default=None, primary_key=True)
    title: str = Field(max_length=100)
    body: str = Field(max_length=1000)
    recipient: str | None = Field(default=None, foreign_key="account.id", index=True)
    created_by: str = Field(max_length=32)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class Friendship(SQLModel, table=True):
    # IDs are sorted into a single canonical key even for simultaneous requests.
    first: str = Field(primary_key=True, foreign_key="account.id")
    second: str = Field(primary_key=True, foreign_key="account.id", index=True)
    requester: str
    note: str
    accepted: bool = False


class FriendChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["request", "accept", "reject", "withdraw"]
    note: Annotated[str, StringConstraints(max_length=200)] = ""


class FriendView(BaseModel):
    signature: str = ""
    user: Profile
    status: Literal["incoming", "outgoing", "friend"]
    note: str


class SendMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
    client_id: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]


class Message(SQLModel, table=True):
    __table_args__ = (UniqueConstraint("sender", "client_id"),)
    id: int | None = Field(default=None, primary_key=True)
    sender: str = Field(foreign_key="account.id", index=True)
    recipient: str = Field(foreign_key="account.id", index=True)
    body: str
    client_id: str
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class MessageView(BaseModel):
    id: int
    sender: str
    body: str
    created_at: datetime


class Appeal(SQLModel, table=True):
    id: str = Field(primary_key=True)
    user_id: str = Field(foreign_key="account.id", index=True)
    body: str
    status: str = "pending"
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC),
                                 sa_column=Column(DateTime(timezone=True), nullable=False))
    decided_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    reply: str = ""
    actor: str | None = None


class AppealRequest(Credentials):
    model_config = ConfigDict(extra="forbid")
    body: Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=2000)]
