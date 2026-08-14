from sqlalchemy import select

from app.api.auth_deps import ACCESS_COOKIE, CSRF_COOKIE, CSRF_HEADER, REFRESH_COOKIE
from app.core.security import create_access_token, hash_password, verify_password
from app.domain.enums import Role
from app.models import RefreshToken, User


class TestPasswordHashing:
    def test_password_is_bcrypt_hashed_not_plaintext(self, db_session):
        user = User(
            username="hashcheck",
            email="h@x.com",
            role=Role.SITE_STAFF,
            hashed_password=hash_password("correct horse battery"),
        )
        db_session.add(user)
        db_session.commit()

        stored = db_session.scalars(select(User).where(User.username == "hashcheck")).one()
        assert stored.hashed_password != "correct horse battery"
        assert stored.hashed_password.startswith("$2b$")
        assert verify_password("correct horse battery", stored.hashed_password)
        assert not verify_password("wrong", stored.hashed_password)

    def test_same_password_yields_different_hashes(self):
        assert hash_password("repeated-password") != hash_password("repeated-password")


class TestLogin:
    def test_valid_credentials_set_session_cookies(self, client, staff_user):
        r = client.post("/api/v1/auth/login", json={"username": "staff", "password": PASSWORD})
        assert r.status_code == 200
        assert r.json()["username"] == "staff"
        assert "password" not in r.text and "hashed" not in r.text
        assert ACCESS_COOKIE in r.cookies
        assert CSRF_COOKIE in r.cookies

    def test_access_cookie_is_httponly(self, client, staff_user):
        r = client.post("/api/v1/auth/login", json={"username": "staff", "password": PASSWORD})
        access = next(h for h in r.headers.get_list("set-cookie") if h.startswith(ACCESS_COOKIE))
        assert "HttpOnly" in access

    def test_csrf_cookie_is_readable_by_js(self, client, staff_user):
        r = client.post("/api/v1/auth/login", json={"username": "staff", "password": PASSWORD})
        csrf = next(h for h in r.headers.get_list("set-cookie") if h.startswith(CSRF_COOKIE))
        assert "HttpOnly" not in csrf

    def test_wrong_password_and_unknown_user_are_indistinguishable(self, client, staff_user):
        wrong = client.post("/api/v1/auth/login", json={"username": "staff", "password": "nope"})
        unknown = client.post("/api/v1/auth/login", json={"username": "ghost", "password": "nope"})
        assert wrong.status_code == unknown.status_code == 401
        assert wrong.json()["detail"] == unknown.json()["detail"]

    def test_inactive_user_is_rejected(self, client, db_session, staff_user):
        staff_user.is_active = False
        db_session.commit()
        r = client.post("/api/v1/auth/login", json={"username": "staff", "password": PASSWORD})
        assert r.status_code == 401

    def test_repeated_failures_lock_the_account(self, client, db_session, staff_user):
        for _ in range(10):
            client.post("/api/v1/auth/login", json={"username": "staff", "password": "bad"})
        r = client.post("/api/v1/auth/login", json={"username": "staff", "password": PASSWORD})
        assert r.status_code == 401
        assert "locked" in r.json()["detail"].lower()


class TestTokenValidation:
    def test_no_credentials_is_401(self, client):
        assert client.get("/api/v1/projects").status_code == 401

    def test_tampered_signature_is_rejected(self, client, staff_user):
        token = create_access_token(user_id=staff_user.id, role=staff_user.role)
        client.cookies.set(ACCESS_COOKIE, token[:-4] + "AAAA")
        assert client.get("/api/v1/projects").status_code == 401

    def test_token_for_deleted_user_is_rejected(self, client, db_session, staff_user):
        token = create_access_token(user_id=staff_user.id, role=staff_user.role)
        db_session.delete(staff_user)
        db_session.commit()
        client.cookies.set(ACCESS_COOKIE, token)
        assert client.get("/api/v1/projects").status_code == 401

    def test_garbage_token_is_rejected(self, client):
        client.cookies.set(ACCESS_COOKIE, "not-a-jwt")
        assert client.get("/api/v1/projects").status_code == 401


class TestCsrf:
    def test_mutation_without_csrf_header_is_refused(self, supervisor_client):
        supervisor_client.headers.pop(CSRF_HEADER, None)
        r = supervisor_client.post("/api/v1/projects", json={"name": "No CSRF"})
        assert r.status_code == 403

    def test_mutation_with_mismatched_csrf_is_refused(self, supervisor_client):
        supervisor_client.headers[CSRF_HEADER] = "some-other-value"
        r = supervisor_client.post("/api/v1/projects", json={"name": "Bad CSRF"})
        assert r.status_code == 403

    def test_reads_do_not_require_csrf(self, supervisor_client):
        supervisor_client.headers.pop(CSRF_HEADER, None)
        assert supervisor_client.get("/api/v1/projects").status_code == 200


class TestRefreshRotation:
    def test_refresh_issues_a_new_token_and_revokes_the_old(self, client, db_session, staff_user):
        client.post("/api/v1/auth/login", json={"username": "staff", "password": PASSWORD})
        original = client.cookies.get(REFRESH_COOKIE)

        r = client.post("/api/v1/auth/refresh")
        assert r.status_code == 200
        assert client.cookies.get(REFRESH_COOKIE) != original

        old = db_session.scalars(
            select(RefreshToken).order_by(RefreshToken.id)
        ).first()
        db_session.refresh(old)
        assert old.revoked_at is not None

    def test_replaying_a_used_refresh_token_kills_the_family(self, client, db_session, staff_user):
        client.post("/api/v1/auth/login", json={"username": "staff", "password": PASSWORD})
        stolen = client.cookies.get(REFRESH_COOKIE)
        client.post("/api/v1/auth/refresh")

        client.cookies.set(REFRESH_COOKIE, stolen)
        assert client.post("/api/v1/auth/refresh").status_code == 401

        live = db_session.scalars(
            select(RefreshToken).where(RefreshToken.revoked_at.is_(None))
        ).all()
        assert live == []

    def test_logout_revokes_and_clears(self, client, staff_user):
        client.post("/api/v1/auth/login", json={"username": "staff", "password": PASSWORD})
        assert client.post("/api/v1/auth/logout").status_code == 200
        assert client.get("/api/v1/auth/me").status_code == 401


PASSWORD = "correct-horse-battery-staple"
