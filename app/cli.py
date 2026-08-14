"""Administrative commands.

The first admin is created here rather than through a public endpoint: a
self-service registration route would let anyone claim an admin account, and a
password baked into a migration would live in version control forever.
"""

import getpass
import sys

import typer
from sqlalchemy import select

from app.core.security import hash_password, validate_password_strength
from app.db.session import SessionLocal
from app.domain.enums import Role
from app.models import User

app = typer.Typer(help="ERP backend administration")


def _prompt_password() -> str:
    for _ in range(3):
        first = getpass.getpass("Password: ")
        try:
            validate_password_strength(first)
        except ValueError as exc:
            typer.secho(f"  {exc}", fg=typer.colors.RED)
            continue
        if first != getpass.getpass("Confirm password: "):
            typer.secho("  Passwords do not match.", fg=typer.colors.RED)
            continue
        return first
    typer.secho("Too many attempts.", fg=typer.colors.RED)
    raise typer.Exit(code=1)


@app.command("create-admin")
def create_admin(
    username: str = typer.Option(..., help="Login name"),
    email: str = typer.Option(..., help="Email address"),
    full_name: str = typer.Option(None, help="Display name"),
) -> None:
    """Create an administrator. The password is prompted, never passed as an argument."""
    with SessionLocal() as db:
        if db.scalars(select(User).where(User.username == username)).first():
            typer.secho(f"User {username!r} already exists.", fg=typer.colors.RED)
            raise typer.Exit(code=1)

        password = _prompt_password()
        db.add(
            User(
                username=username,
                email=email,
                full_name=full_name,
                role=Role.ADMIN,
                hashed_password=hash_password(password),
                is_active=True,
            )
        )
        db.commit()
    typer.secho(f"Created admin {username!r}.", fg=typer.colors.GREEN)


@app.command("create-user")
def create_user(
    username: str = typer.Option(..., help="Login name"),
    email: str = typer.Option(..., help="Email address"),
    role: Role = typer.Option(Role.SITE_STAFF, help="admin | supervisor | site_staff"),
    full_name: str = typer.Option(None, help="Display name"),
) -> None:
    with SessionLocal() as db:
        if db.scalars(select(User).where(User.username == username)).first():
            typer.secho(f"User {username!r} already exists.", fg=typer.colors.RED)
            raise typer.Exit(code=1)
        password = _prompt_password()
        db.add(
            User(
                username=username,
                email=email,
                full_name=full_name,
                role=role,
                hashed_password=hash_password(password),
                is_active=True,
            )
        )
        db.commit()
    typer.secho(f"Created {role.value} {username!r}.", fg=typer.colors.GREEN)


@app.command("reset-password")
def reset_password(username: str = typer.Option(..., help="Login name")) -> None:
    with SessionLocal() as db:
        user = db.scalars(select(User).where(User.username == username)).one_or_none()
        if user is None:
            typer.secho(f"No such user {username!r}.", fg=typer.colors.RED)
            raise typer.Exit(code=1)
        user.hashed_password = hash_password(_prompt_password())
        user.failed_login_count = 0
        user.locked_until = None
        db.commit()
    typer.secho(f"Password reset for {username!r}.", fg=typer.colors.GREEN)


@app.command("list-users")
def list_users() -> None:
    with SessionLocal() as db:
        users = db.scalars(select(User).order_by(User.id)).all()
        if not users:
            typer.echo(
                "No users yet. Run:\n"
                "  python -m app.cli create-admin --username <name> --email <email>"
            )
            return
        for u in users:
            state = "active" if u.is_active else "disabled"
            typer.echo(f"{u.id:>4}  {u.username:<20} {u.role:<12} {state}")


if __name__ == "__main__":
    try:
        app()
    except KeyboardInterrupt:
        sys.exit(130)
