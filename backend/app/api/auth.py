import secrets

from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.api.deps import CurrentUser, DatabaseSession
from app.core.security import create_access_token, hash_password, verify_password
from app.core.auth_rate_limit import enforce_auth_rate_limit
from app.models.user import User
from app.schemas.auth import AuthResponse, LoginRequest, RegisterRequest, RegistrationResponse
from app.schemas.common import UserRead

router = APIRouter(prefix="/auth", tags=["authentication"])
_DUMMY_PASSWORD_HASH = hash_password(secrets.token_urlsafe(32))
_REGISTRATION_DETAIL = "If an account can be created for this address, it is ready. Sign in to continue."


def build_auth_response(user: User) -> AuthResponse:
    return AuthResponse(access_token=create_access_token(user.id), user=UserRead.model_validate(user))


@router.post("/register", response_model=RegistrationResponse, status_code=status.HTTP_202_ACCEPTED)
def register(payload: RegisterRequest, request: Request, db: DatabaseSession) -> RegistrationResponse:
    enforce_auth_rate_limit(request)
    user = User(email=str(payload.email), password_hash=hash_password(payload.password))
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
    return RegistrationResponse(detail=_REGISTRATION_DETAIL)


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, request: Request, db: DatabaseSession) -> AuthResponse:
    enforce_auth_rate_limit(request)
    user = db.scalar(select(User).where(User.email == str(payload.email)))
    password_hash = user.password_hash if user is not None else _DUMMY_PASSWORD_HASH
    password_is_valid = verify_password(payload.password, password_hash)
    if user is None or not password_is_valid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Email or password is incorrect.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return build_auth_response(user)


@router.get("/me", response_model=UserRead)
def read_current_user(user: CurrentUser) -> UserRead:
    return UserRead.model_validate(user)
