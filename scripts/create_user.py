import argparse
import getpass
import sys
from collections.abc import Callable

from app.core.database import SessionLocal
from app.models.enums import UserRole
from app.services.users import UserError, create_user


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Create a dashboard user")
    parser.add_argument("email")
    parser.add_argument("name")
    parser.add_argument("role", choices=[role.value for role in UserRole])
    return parser.parse_args(argv)


def ask_password() -> str:
    password = getpass.getpass("Password: ")
    if getpass.getpass("Repeat password: ") != password:
        raise UserError("Passwords do not match")
    return password


def main(
    argv: list[str] | None = None,
    read_password: Callable[[], str] = ask_password,
    session_factory=SessionLocal,
) -> int:
    args = parse_args(argv)
    try:
        password = read_password()
        with session_factory() as session:
            user = create_user(session, args.email, args.name, password, UserRole(args.role))
            session.commit()
            print(f"Created {user.role.value} {user.email} (id {user.id})")
    except UserError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
