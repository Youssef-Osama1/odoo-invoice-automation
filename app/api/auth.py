from fastapi import APIRouter

from app.api.deps import AppSettings, CurrentUser, DbSession, unauthorized
from app.core.security import create_access_token
from app.schemas.auth import LoginRequest, TokenResponse, UserRead
from app.services.users import authenticate

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login")
def login(body: LoginRequest, session: DbSession, settings: AppSettings) -> TokenResponse:
    user = authenticate(session, body.email, body.password)
    if user is None:
        raise unauthorized("Wrong email or password")
    token = create_access_token(
        user.id, settings.jwt_secret.get_secret_value(), settings.access_token_minutes
    )
    return TokenResponse(access_token=token, user=UserRead.model_validate(user))


@router.get("/me")
def me(user: CurrentUser) -> UserRead:
    return UserRead.model_validate(user)
