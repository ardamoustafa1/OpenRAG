from pydantic import BaseModel, ConfigDict, EmailStr


class Token(BaseModel):
    access_token: str
    refresh_token: str | None = None
    token_type: str = "bearer"


class TokenData(BaseModel):
    sub: str | None = None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class MFALoginRequest(BaseModel):
    """Used when a user has MFA enabled — sends email, password AND TOTP code.

    `mfa_code` also accepts a single-use recovery code for users who have
    lost access to their authenticator app.
    """

    email: EmailStr
    password: str
    mfa_code: str


class RefreshTokenRequest(BaseModel):
    refresh_token: str


class MFASetupResponse(BaseModel):
    secret: str
    provisioning_uri: str
    # Shown exactly once. Only their hashes are persisted, so they cannot be
    # recovered afterwards — the user must store them now.
    recovery_codes: list[str] = []


class MFAVerifyRequest(BaseModel):
    code: str


class MFADisableRequest(BaseModel):
    """Disabling MFA requires re-proving both factors."""

    password: str
    code: str


class PasswordResetRequest(BaseModel):
    email: EmailStr


class PasswordResetConfirm(BaseModel):
    token: str
    new_password: str


class UserProfileUpdate(BaseModel):
    name: str | None = None
    # Cannot update role or email through standard profile update

    model_config = ConfigDict(from_attributes=True)
