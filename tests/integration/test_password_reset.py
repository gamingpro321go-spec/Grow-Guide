"""CLI password reset.

``create-admin`` refuses to touch an account that already exists, which left
no supported way to recover a locked-out administrator short of deleting the
account -- and deleting it would change its id and orphan every audit row
pointing at it. These tests pin the reset path and the properties that make it
safe.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.security import MIN_PASSWORD_LENGTH, hash_password, verify_password
from app.cli import main
from app.database.models import AuditLog, User, UserRole

OLD_PASSWORD = "Original-Pass-2026!"
NEW_PASSWORD = "Replacement-Pass-2026!"
EMAIL = "locked-out@foundry.test"


@pytest.fixture
def existing_user(db: Session) -> User:
    """An account with a full set of fields, so preservation is observable."""
    user = User(
        email=EMAIL,
        full_name="Locked Out Administrator",
        hashed_password=hash_password(OLD_PASSWORD),
        role=UserRole.SUBJECT_MATTER_REVIEWER,
        is_active=True,
        qualification="Veterinary registration 12345",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _reload(db: Session, email: str = EMAIL) -> User | None:
    db.expire_all()
    return db.scalar(select(User).where(User.email == email))


def _audit_rows(db: Session, action: str) -> list[AuditLog]:
    return list(
        db.scalars(
            select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.created_at)
        )
    )


class TestSuccessfulReset:
    def test_the_command_succeeds(self, db: Session, existing_user: User) -> None:
        assert main(["reset-password", "--email", EMAIL, "--password", NEW_PASSWORD]) == 0

    def test_the_stored_hash_changes(self, db: Session, existing_user: User) -> None:
        before = existing_user.hashed_password
        main(["reset-password", "--email", EMAIL, "--password", NEW_PASSWORD])
        assert _reload(db).hashed_password != before

    def test_the_new_password_verifies(self, db: Session, existing_user: User) -> None:
        main(["reset-password", "--email", EMAIL, "--password", NEW_PASSWORD])
        assert verify_password(NEW_PASSWORD, _reload(db).hashed_password) is True

    def test_the_old_password_no_longer_verifies(
        self, db: Session, existing_user: User
    ) -> None:
        main(["reset-password", "--email", EMAIL, "--password", NEW_PASSWORD])
        assert verify_password(OLD_PASSWORD, _reload(db).hashed_password) is False

    def test_the_email_lookup_is_case_insensitive(
        self, db: Session, existing_user: User
    ) -> None:
        """Addresses are stored lower-cased; a shouted address must still match."""
        assert (
            main(
                [
                    "reset-password",
                    "--email",
                    "  LOCKED-OUT@FOUNDRY.TEST  ",
                    "--password",
                    NEW_PASSWORD,
                ]
            )
            == 0
        )
        assert verify_password(NEW_PASSWORD, _reload(db).hashed_password)

    def test_resetting_twice_works(self, db: Session, existing_user: User) -> None:
        third = "Third-Password-2026!"
        main(["reset-password", "--email", EMAIL, "--password", NEW_PASSWORD])
        main(["reset-password", "--email", EMAIL, "--password", third])
        stored = _reload(db).hashed_password
        assert verify_password(third, stored)
        assert not verify_password(NEW_PASSWORD, stored)


class TestAuthenticationAfterReset:
    def test_the_new_password_authenticates_against_the_api(
        self, client: TestClient, db: Session, existing_user: User
    ) -> None:
        main(["reset-password", "--email", EMAIL, "--password", NEW_PASSWORD])
        response = client.post(
            "/api/v1/auth/login", data={"username": EMAIL, "password": NEW_PASSWORD}
        )
        assert response.status_code == 200, response.text
        assert response.json()["access_token"]
        assert response.json()["user"]["email"] == EMAIL

    def test_the_old_password_is_rejected_by_the_api(
        self, client: TestClient, db: Session, existing_user: User
    ) -> None:
        main(["reset-password", "--email", EMAIL, "--password", NEW_PASSWORD])
        response = client.post(
            "/api/v1/auth/login", data={"username": EMAIL, "password": OLD_PASSWORD}
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "Incorrect email or password"

    def test_the_old_password_worked_before_the_reset(
        self, client: TestClient, existing_user: User
    ) -> None:
        """Guards the test above: the old password must have been valid first."""
        response = client.post(
            "/api/v1/auth/login", data={"username": EMAIL, "password": OLD_PASSWORD}
        )
        assert response.status_code == 200

    def test_the_issued_token_works_on_a_protected_route(
        self, client: TestClient, db: Session, existing_user: User
    ) -> None:
        main(["reset-password", "--email", EMAIL, "--password", NEW_PASSWORD])
        token = client.post(
            "/api/v1/auth/login", data={"username": EMAIL, "password": NEW_PASSWORD}
        ).json()["access_token"]
        me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert me.status_code == 200
        assert me.json()["role"] == "subject_matter_reviewer"


class TestAccountFieldsArePreserved:
    def test_every_other_field_is_untouched(
        self, db: Session, existing_user: User
    ) -> None:
        before = {
            "id": existing_user.id,
            "email": existing_user.email,
            "full_name": existing_user.full_name,
            "role": existing_user.role,
            "is_active": existing_user.is_active,
            "qualification": existing_user.qualification,
            "created_at": existing_user.created_at,
            "last_login_at": existing_user.last_login_at,
        }
        main(["reset-password", "--email", EMAIL, "--password", NEW_PASSWORD])

        after = _reload(db)
        for field, value in before.items():
            assert getattr(after, field) == value, f"{field} changed during reset"

    def test_the_account_is_not_recreated(
        self, db: Session, existing_user: User
    ) -> None:
        """A new row would change the id and orphan existing audit entries."""
        original_id = existing_user.id
        main(["reset-password", "--email", EMAIL, "--password", NEW_PASSWORD])
        assert _reload(db).id == original_id
        assert db.scalar(select(User).where(User.email == EMAIL)) is not None
        assert len(list(db.scalars(select(User)))) == 1

    def test_a_deactivated_account_stays_deactivated(
        self, db: Session, existing_user: User
    ) -> None:
        """Resetting a password must not quietly re-enable a disabled account."""
        existing_user.is_active = False
        db.commit()

        assert main(["reset-password", "--email", EMAIL, "--password", NEW_PASSWORD]) == 0
        assert _reload(db).is_active is False

    def test_other_accounts_are_not_affected(self, db: Session, existing_user: User) -> None:
        other = User(
            email="bystander@foundry.test",
            hashed_password=hash_password(OLD_PASSWORD),
            role=UserRole.VIEWER,
            is_active=True,
        )
        db.add(other)
        db.commit()
        other_hash = other.hashed_password

        main(["reset-password", "--email", EMAIL, "--password", NEW_PASSWORD])

        unchanged = _reload(db, "bystander@foundry.test")
        assert unchanged.hashed_password == other_hash
        assert verify_password(OLD_PASSWORD, unchanged.hashed_password)


class TestMissingAccount:
    def test_an_unknown_email_fails_with_a_nonzero_exit(self, db: Session) -> None:
        assert (
            main(["reset-password", "--email", "ghost@nowhere.test", "--password", NEW_PASSWORD])
            == 1
        )

    def test_the_error_is_actionable(
        self, db: Session, capsys: pytest.CaptureFixture[str]
    ) -> None:
        main(["reset-password", "--email", "ghost@nowhere.test", "--password", NEW_PASSWORD])
        error = capsys.readouterr().err
        assert "ghost@nowhere.test" in error
        assert "create-admin" in error

    def test_nothing_is_created_for_an_unknown_email(self, db: Session) -> None:
        """A reset must never become an account-creation side effect."""
        main(["reset-password", "--email", "ghost@nowhere.test", "--password", NEW_PASSWORD])
        assert list(db.scalars(select(User))) == []
        assert _audit_rows(db, "user.password_reset") == []

    def test_an_unknown_actor_email_is_refused(
        self, db: Session, existing_user: User
    ) -> None:
        before = existing_user.hashed_password
        assert (
            main(
                [
                    "reset-password",
                    "--email",
                    EMAIL,
                    "--password",
                    NEW_PASSWORD,
                    "--actor-email",
                    "ghost@nowhere.test",
                ]
            )
            == 1
        )
        # The password must NOT have been changed by a run that then failed.
        assert _reload(db).hashed_password == before


class TestPasswordStrengthIsEnforced:
    @pytest.mark.parametrize(
        "weak",
        [
            "short1!A",  # under the minimum length
            "alllowercaseonly",  # only one character class
            "ALLUPPERCASEONLY",  # only one character class
            "1234567890123456",  # digits only
        ],
    )
    def test_a_weak_password_is_rejected(
        self, db: Session, existing_user: User, weak: str
    ) -> None:
        before = existing_user.hashed_password
        assert main(["reset-password", "--email", EMAIL, "--password", weak]) == 1
        assert _reload(db).hashed_password == before, "a rejected reset must not write"

    def test_the_rejection_explains_the_rule_without_echoing_the_password(
        self, db: Session, existing_user: User, capsys: pytest.CaptureFixture[str]
    ) -> None:
        secret = "tiny1!A"
        main(["reset-password", "--email", EMAIL, "--password", secret])
        captured = capsys.readouterr()
        assert str(MIN_PASSWORD_LENGTH) in captured.err
        assert secret not in captured.err
        assert secret not in captured.out

    def test_an_over_long_password_is_rejected(
        self, db: Session, existing_user: User
    ) -> None:
        """bcrypt truncates at 72 bytes; silently using a prefix is worse."""
        before = existing_user.hashed_password
        assert main(["reset-password", "--email", EMAIL, "--password", "A1!" + "x" * 80]) == 1
        assert _reload(db).hashed_password == before


class TestTheSecretIsNeverExposed:
    def test_the_password_is_not_printed(
        self, db: Session, existing_user: User, capsys: pytest.CaptureFixture[str]
    ) -> None:
        main(["reset-password", "--email", EMAIL, "--password", NEW_PASSWORD])
        captured = capsys.readouterr()
        assert NEW_PASSWORD not in captured.out
        assert NEW_PASSWORD not in captured.err
        # The confirmation still identifies the account that changed.
        assert EMAIL in captured.out

    def test_the_hash_is_not_printed(
        self, db: Session, existing_user: User, capsys: pytest.CaptureFixture[str]
    ) -> None:
        main(["reset-password", "--email", EMAIL, "--password", NEW_PASSWORD])
        captured = capsys.readouterr()
        stored = _reload(db).hashed_password
        assert stored not in captured.out
        assert stored not in captured.err
        assert "$2b$" not in captured.out

    def test_the_password_is_not_stored_in_plaintext(
        self, db: Session, existing_user: User
    ) -> None:
        stored = _reload(db).hashed_password
        main(["reset-password", "--email", EMAIL, "--password", NEW_PASSWORD])
        stored = _reload(db).hashed_password
        assert NEW_PASSWORD not in stored
        assert stored.startswith("$2b$"), "must be a bcrypt hash"
        assert len(stored) == 60

    def test_the_password_appears_nowhere_in_the_database(
        self, db: Session, existing_user: User
    ) -> None:
        """Scan every text column of every table for the plaintext."""
        from sqlalchemy import String, Text
        from sqlalchemy import select as sa_select

        from app.database.models import Base

        main(["reset-password", "--email", EMAIL, "--password", NEW_PASSWORD])
        db.commit()

        for table in Base.metadata.sorted_tables:
            text_columns = [
                column
                for column in table.columns
                if isinstance(column.type, String | Text)
            ]
            if not text_columns:
                continue
            for row in db.execute(sa_select(*text_columns)):
                for value in row:
                    if isinstance(value, str):
                        assert NEW_PASSWORD not in value, (
                            f"plaintext password found in {table.name}"
                        )

    def test_the_audit_payload_holds_no_credential(
        self, db: Session, existing_user: User
    ) -> None:
        main(["reset-password", "--email", EMAIL, "--password", NEW_PASSWORD])
        row = _audit_rows(db, "user.password_reset")[-1]
        serialised = f"{row.summary} {row.payload}"
        assert NEW_PASSWORD not in serialised
        assert OLD_PASSWORD not in serialised
        assert "$2b$" not in serialised
        assert _reload(db).hashed_password not in serialised


class TestAuditTrail:
    def test_the_reset_is_recorded(self, db: Session, existing_user: User) -> None:
        main(["reset-password", "--email", EMAIL, "--password", NEW_PASSWORD])
        rows = _audit_rows(db, "user.password_reset")
        assert len(rows) == 1
        assert rows[0].entity_type == "user"
        assert rows[0].entity_id == existing_user.id
        assert rows[0].outcome == "success"
        assert EMAIL in rows[0].summary

    def test_an_unattributed_reset_names_the_cli(
        self, db: Session, existing_user: User
    ) -> None:
        main(["reset-password", "--email", EMAIL, "--password", NEW_PASSWORD])
        row = _audit_rows(db, "user.password_reset")[-1]
        assert row.actor_type == "cli"
        assert row.actor_label == "cli:reset-password"
        # No human identity is invented for an operator who did not sign in.
        assert row.actor_id is None

    def test_a_reset_can_be_attributed_to_an_operator(
        self, db: Session, existing_user: User, admin_user: User
    ) -> None:
        main(
            [
                "reset-password",
                "--email",
                EMAIL,
                "--password",
                NEW_PASSWORD,
                "--actor-email",
                admin_user.email,
            ]
        )
        row = _audit_rows(db, "user.password_reset")[-1]
        assert row.actor_type == "user"
        assert row.actor_email == admin_user.email
        assert row.actor_id == admin_user.id

    def test_the_payload_records_what_was_preserved(
        self, db: Session, existing_user: User
    ) -> None:
        main(["reset-password", "--email", EMAIL, "--password", NEW_PASSWORD])
        payload = _audit_rows(db, "user.password_reset")[-1].payload
        assert payload["email"] == EMAIL
        assert payload["preserved"]["role"] == "subject_matter_reviewer"
        assert payload["preserved"]["is_active"] is True
        assert payload["preserved"]["full_name"] == "Locked Out Administrator"

    def test_earlier_audit_history_survives_the_reset(
        self, db: Session, existing_user: User
    ) -> None:
        """The account keeps its id, so its existing trail still points at it."""
        from app.services import audit as audit_service

        audit_service.record(
            db,
            action="auth.login",
            actor=audit_service.user_actor(existing_user),
            entity_type="user",
            entity_id=existing_user.id,
            summary="earlier sign-in",
        )
        db.commit()

        main(["reset-password", "--email", EMAIL, "--password", NEW_PASSWORD])

        earlier = _audit_rows(db, "auth.login")
        assert len(earlier) == 1
        assert earlier[0].actor_id == existing_user.id


class TestListUsers:
    def test_it_lists_accounts_without_credentials(
        self, db: Session, existing_user: User, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main(["list-users"]) == 0
        out = capsys.readouterr().out
        assert EMAIL in out
        assert "subject_matter_reviewer" in out
        assert "$2b$" not in out
        assert existing_user.hashed_password not in out

    def test_an_empty_database_says_so(
        self, db: Session, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main(["list-users"]) == 0
        assert "No accounts exist" in capsys.readouterr().out


class TestCreateAdminStillRefusesExistingAccounts:
    def test_create_admin_does_not_change_an_existing_password(
        self, db: Session, existing_user: User, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """The original problem: create-admin cannot be used to reset.

        It must keep refusing rather than silently overwriting an account.
        """
        before = existing_user.hashed_password
        assert main(["create-admin", "--email", EMAIL, "--password", NEW_PASSWORD]) == 1
        assert "already exists" in capsys.readouterr().err
        assert _reload(db).hashed_password == before
        assert verify_password(OLD_PASSWORD, _reload(db).hashed_password)
