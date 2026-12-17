from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password, verify_password
from app.models import User
from app.models.enums import UserRole

MIN_PASSWORD_LENGTH = 8


class UserError(Exception):
    pass


def normalize_email(email: str) -> str:
    return email.strip().lower()


def find_user(session: Session, email: str) -> User | None:
    return session.scalars(select(User).where(User.email == normalize_email(email))).one_or_none()


def create_user(session: Session, email: str, name: str, password: str, role: UserRole) -> User:
    email = normalize_email(email)
    if "@" not in email:
        raise UserError("Email is not valid")
    if not name.strip():
        raise UserError("Name is required")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise UserError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
    if find_user(session, email) is not None:
        raise UserError(f"A user with email {email} already exists")
    user = User(email=email, name=name.strip(), password_hash=hash_password(password), role=role)
    session.add(user)
    session.flush()
    return user


def authenticate(session: Session, email: str, password: str) -> User | None:
    user = find_user(session, email)
    if not verify_password(password, user.password_hash if user else None):
        return None
    if not user.is_active:
        return None
    return user
