from contextlib import nullcontext

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.core.security import hash_password, verify_password
from app.models import User
from app.models.enums import UserRole
from app.services.users import UserError, authenticate, create_user, find_user
from scripts import create_user as create_user_script

PASSWORD = "correct horse"


@pytest.fixture
def clerk(db_session) -> User:
    return create_user(db_session, " Clerk@GenZs.example ", "Mona", PASSWORD, UserRole.CLERK)


def test_user_role_values():
    assert [role.value for role in UserRole] == ["clerk", "manager"]


def test_password_is_hashed_and_verified():
    password_hash = hash_password(PASSWORD)

    assert password_hash != PASSWORD
    assert verify_password(PASSWORD, password_hash)
    assert not verify_password("wrong password", password_hash)
    assert not verify_password(PASSWORD, None)


def test_create_user_normalizes_email_and_hashes_password(clerk):
    assert clerk.email == "clerk@genzs.example"
    assert clerk.name == "Mona"
    assert clerk.role is UserRole.CLERK
    assert clerk.is_active is True
    assert verify_password(PASSWORD, clerk.password_hash)


def test_find_user_ignores_case(db_session, clerk):
    assert find_user(db_session, "CLERK@genzs.example") == clerk


@pytest.mark.parametrize(
    ("email", "name", "password", "message"),
    [
        ("not-an-email", "Mona", PASSWORD, "Email is not valid"),
        ("a@b.example", " ", PASSWORD, "Name is required"),
        ("a@b.example", "Mona", "short", "Password must be at least 8 characters"),
    ],
)
def test_create_user_rejects_bad_input(db_session, email, name, password, message):
    with pytest.raises(UserError, match=message):
        create_user(db_session, email, name, password, UserRole.CLERK)


def test_create_user_rejects_a_taken_email(db_session, clerk):
    with pytest.raises(UserError, match="already exists"):
        create_user(db_session, "clerk@genzs.example", "Other", PASSWORD, UserRole.MANAGER)


def test_email_is_unique_in_the_database(db_session, clerk):
    db_session.add(User(email=clerk.email, name="Copy", password_hash="x", role=UserRole.CLERK))
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_authenticate(db_session, clerk):
    assert authenticate(db_session, "clerk@genzs.example", PASSWORD) == clerk
    assert authenticate(db_session, "clerk@genzs.example", "wrong password") is None
    assert authenticate(db_session, "nobody@genzs.example", PASSWORD) is None


def test_inactive_user_cannot_authenticate(db_session, clerk):
    clerk.is_active = False

    assert authenticate(db_session, "clerk@genzs.example", PASSWORD) is None


def test_script_creates_a_user(db_session, capsys):
    code = create_user_script.main(
        ["boss@genzs.example", "Karim", "manager"],
        read_password=lambda: PASSWORD,
        session_factory=lambda: nullcontext(db_session),
    )

    assert code == 0
    user = db_session.scalars(select(User)).one()
    assert (user.email, user.role) == ("boss@genzs.example", UserRole.MANAGER)
    assert "Created manager boss@genzs.example" in capsys.readouterr().out


def test_script_reports_errors(db_session, capsys):
    code = create_user_script.main(
        ["boss@genzs.example", "Karim", "manager"],
        read_password=lambda: "short",
        session_factory=lambda: nullcontext(db_session),
    )

    assert code == 1
    assert "Password must be at least 8" in capsys.readouterr().err


def test_script_rejects_an_unknown_role():
    with pytest.raises(SystemExit):
        create_user_script.main(["a@b.example", "A", "admin"], read_password=lambda: PASSWORD)
