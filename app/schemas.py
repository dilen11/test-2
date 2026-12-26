"""Request and response bodies."""

from typing import Annotated, Literal

from pydantic import BaseModel, EmailStr, Field, StringConstraints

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


class MemberOut(BaseModel):
    user_id: int
    email: str
    name: str
    role: Role
