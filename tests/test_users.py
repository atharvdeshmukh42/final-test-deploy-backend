"""Role-scoped user management: who can see, create, edit, and reset whom.

The hierarchy under test is admin → supervisor → site staff. An admin manages
everyone and appoints supervisors; a supervisor appoints and manages the whole
site-staff workforce but never supervisors or admins; site staff manage no one.
Passwords are set at creation and reset only by a higher authority.
"""

PASSWORD = "correct-horse-battery-staple"


def _new_user(role: str, **overrides):
    body = {
        "username": overrides.get("username", "newbie"),
        "email": overrides.get("email", "newbie@example.com"),
        "full_name": overrides.get("full_name", "New Person"),
        "password": PASSWORD,
        "role": role,
    }
    return body


class TestVisibility:
    def test_admin_sees_everyone(self, admin_client, supervisor_user, staff_user):
        items = admin_client.get("/api/v1/users").json()["items"]
        usernames = {u["username"] for u in items}
        assert {"admin", "supervisor", "staff"} <= usernames

    def test_supervisor_sees_all_site_staff_but_not_supervisors(
        self, supervisor_client, supervisor_user, staff_user, db_session
    ):
        from app.core.security import hash_password
        from app.domain.enums import Role
        from app.models import User

        # A second supervisor's staff, appointed by no one this actor knows.
        other = User(
            username="othersstaff",
            email="os@example.test",
            role=Role.SITE_STAFF,
            hashed_password=hash_password(PASSWORD),
            is_active=True,
        )
        db_session.add(other)
        db_session.commit()

        items = supervisor_client.get("/api/v1/users").json()["items"]
        roles = {u["role"] for u in items}
        usernames = {u["username"] for u in items}
        # Every site-staff member is visible, regardless of who appointed them…
        assert {"staff", "othersstaff"} <= usernames
        # …and supervisors/admins never appear in a supervisor's list.
        assert roles == {"site_staff"}

    def test_site_staff_cannot_list_users(self, staff_client):
        assert staff_client.get("/api/v1/users").status_code == 403


class TestCreate:
    def test_admin_creates_a_supervisor(self, admin_client):
        r = admin_client.post(
            "/api/v1/users", json=_new_user("supervisor", username="sup2", email="sup2@x.example.com")
        )
        assert r.status_code == 201, r.text
        assert r.json()["role"] == "supervisor"
        assert r.json()["manager_id"] is None

    def test_admin_cannot_create_another_admin(self, admin_client):
        r = admin_client.post(
            "/api/v1/users", json=_new_user("admin", username="admin2", email="admin2@x.example.com")
        )
        assert r.status_code == 403

    def test_supervisor_creates_site_staff_reporting_to_them(
        self, supervisor_client, supervisor_user
    ):
        r = supervisor_client.post(
            "/api/v1/users", json=_new_user("site_staff", username="staffone", email="s1@x.example.com")
        )
        assert r.status_code == 201, r.text
        assert r.json()["role"] == "site_staff"
        assert r.json()["manager_id"] == supervisor_user.id

    def test_supervisor_cannot_create_a_supervisor(self, supervisor_client):
        r = supervisor_client.post(
            "/api/v1/users", json=_new_user("supervisor", username="suptwo", email="s2@x.example.com")
        )
        assert r.status_code == 403

    def test_site_staff_cannot_create_users(self, staff_client):
        r = staff_client.post(
            "/api/v1/users", json=_new_user("site_staff", username="staffthree", email="s3@x.example.com")
        )
        assert r.status_code == 403

    def test_duplicate_username_is_rejected(self, admin_client, staff_user):
        r = admin_client.post(
            "/api/v1/users", json=_new_user("site_staff", username="staff", email="other@x.example.com")
        )
        assert r.status_code == 409


class TestUpdate:
    def test_admin_can_deactivate_a_supervisor(self, admin_client, supervisor_user):
        r = admin_client.patch(
            f"/api/v1/users/{supervisor_user.id}", json={"is_active": False}
        )
        assert r.status_code == 200
        assert r.json()["is_active"] is False

    def test_admin_cannot_deactivate_self(self, admin_client, admin_user):
        r = admin_client.patch(f"/api/v1/users/{admin_user.id}", json={"is_active": False})
        assert r.status_code == 409

    def test_supervisor_can_deactivate_any_site_staff(
        self, supervisor_client, staff_user
    ):
        # staff_user reports to no one, yet a supervisor manages all site staff.
        r = supervisor_client.patch(f"/api/v1/users/{staff_user.id}", json={"is_active": False})
        assert r.status_code == 200
        assert r.json()["is_active"] is False

    def test_supervisor_cannot_touch_another_supervisor(
        self, supervisor_client, admin_user
    ):
        # A supervisor never sees supervisors or admins — hidden as 404.
        r = supervisor_client.patch(f"/api/v1/users/{admin_user.id}", json={"is_active": False})
        assert r.status_code == 404

    def test_supervisor_cannot_change_a_role(
        self, supervisor_client, staff_user
    ):
        r = supervisor_client.patch(
            f"/api/v1/users/{staff_user.id}", json={"role": "supervisor"}
        )
        assert r.status_code == 403


class TestPasswordReset:
    def test_admin_resets_a_supervisor_password(
        self, admin_client, supervisor_user, client
    ):
        r = admin_client.post(
            f"/api/v1/users/{supervisor_user.id}/reset-password",
            json={"new_password": "brand-new-strong-password"},
        )
        assert r.status_code == 200, r.text
        # The new password now works.
        login = client.post(
            "/api/v1/auth/login",
            json={"username": "supervisor", "password": "brand-new-strong-password"},
        )
        assert login.status_code == 200

    def test_supervisor_resets_site_staff_password(self, supervisor_client, staff_user):
        r = supervisor_client.post(
            f"/api/v1/users/{staff_user.id}/reset-password",
            json={"new_password": "another-strong-password"},
        )
        assert r.status_code == 200, r.text

    def test_supervisor_cannot_reset_a_supervisor(self, supervisor_client, admin_user):
        r = supervisor_client.post(
            f"/api/v1/users/{admin_user.id}/reset-password",
            json={"new_password": "another-strong-password"},
        )
        assert r.status_code == 404

    def test_site_staff_cannot_reset_passwords(self, staff_client, supervisor_user):
        r = staff_client.post(
            f"/api/v1/users/{supervisor_user.id}/reset-password",
            json={"new_password": "another-strong-password"},
        )
        assert r.status_code == 403

    def test_weak_password_is_rejected(self, admin_client, supervisor_user):
        r = admin_client.post(
            f"/api/v1/users/{supervisor_user.id}/reset-password",
            json={"new_password": "short"},
        )
        assert r.status_code == 422
