import uuid

from fastapi_users.schemas import BaseUserCreate
from pydantic import BaseModel, EmailStr, Field, field_validator


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=1024)
    organization_name: str = Field(min_length=1, max_length=200)

    @field_validator("organization_name")
    @classmethod
    def nonblank_organization_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Organization name is required")
        return value


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=1024)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=1, max_length=4096)


class UserCreate(BaseUserCreate):
    home_organization_id: uuid.UUID


class RegisterResponse(BaseModel):
    user_id: uuid.UUID
    organization_id: uuid.UUID


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class BrowserAccessToken(BaseModel):
    access_token: str
    token_type: str = "bearer"


class OrganizationMe(BaseModel):
    id: uuid.UUID
    name: str
    role: str
    public_chat_slug: str
