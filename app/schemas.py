"""Request and response bodies."""

from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    EmailStr,
    Field,
    StringConstraints,
    model_validator,
)

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class RegisterIn(BaseModel):
    email: EmailStr
    name: Name
    password: str = Field(min_length=8, max_length=200)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=200)


class UserOut(BaseModel):
    id: int
    email: str
    name: str
    created_at: str


class TokenOut(BaseModel):
    token: str
    expires_at: str


Role = Literal["owner", "member"]


class TeamIn(BaseModel):
    name: Name


class TeamOut(BaseModel):
    id: int
    name: str
    created_at: str
    role: Role  # The caller's own role.


class MemberIn(BaseModel):
    email: EmailStr
    role: Role = "member"


class RoleIn(BaseModel):
    role: Role


class MemberOut(BaseModel):
    user_id: int
    email: str
    name: str
    role: Role


Visibility = Literal["private", "team"]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Body = Annotated[str, StringConstraints(max_length=100_000)]
Tag = Annotated[
    str,
    StringConstraints(strip_whitespace=True, to_lower=True, min_length=1, max_length=50),
]
Tags = Annotated[list[Tag], Field(max_length=20), AfterValidator(lambda tags: sorted(set(tags)))]


class NoteIn(BaseModel):
    title: Title
    body: Body = ""
    tags: Tags = []
    visibility: Visibility = "team"


class NotePatch(BaseModel):
    """Only the fields that were sent are changed. `tags` replaces the whole list."""

    # The None defaults mean "not sent"; an explicit null fails validation.
    title: Title = None
    body: Body = None
    tags: Tags = None
    visibility: Visibility = None

    @model_validator(mode="after")
    def not_empty(self):
        if not self.model_fields_set:
            raise ValueError("Send at least one field to change")
        return self


class NoteOut(BaseModel):
    id: int
    team_id: int
    author_id: int
    updated_by: int
    title: str
    body: str
    tags: list[str]
    visibility: Visibility
    version: int
    created_at: str
    updated_at: str
    deleted_at: str | None


class VersionSummary(BaseModel):
    version: int
    title: str
    visibility: Visibility
    edited_by: int
    created_at: str


class VersionOut(VersionSummary):
    body: str
    tags: list[str]


class NotePage(BaseModel):
    items: list[NoteOut]
    next_cursor: str | None
