"""The audit trail: recorded for the actions that matter, readable by admins of that business only, never
holding secrets, and never able to break the action it describes."""
# ruff: noqa: F811  (a pytest fixture imported from another module is "redefined" by test parameters)

import pytest
from sqlalchemy import text

import app.services.audit as audit_module
from app.db.models import AuditEvent
from app.services.audit import clean_metadata
from tests.factories import add_member
from tests.integration.test_e2e_workflows import (  # noqa: F401  (shop is a fixture)
    API,
    PHONE,
    Shop,
    known_rahul,
    shop,
)


async def trail(shop: Shop, **params: object) -> list[dict]:
    return (await shop.get("/audit", limit=100, **params))["items"]


# ---------------------------------------------------------------------------------- what is recorded


async def test_the_actions_that_matter_are_recorded_with_who_and_what(shop: Shop) -> None:
    await known_rahul(shop)
    r = await shop.client.patch(
        f"{API}/settings", json={"ai_enabled": False, "service_area": "Coimbatore"}, headers=shop.h
    )
    assert r.status_code == 200
    r = await shop.client.put(
        f"{API}/integrations/telephony/consent",
        json={"basis": "Callers hear a WhatsApp notice in the call flow"},
        headers=shop.h,
    )
    assert r.status_code == 200
    (lead,) = [i for i in (await shop.get("/leads"))["items"]]
    erased = await shop.client.delete(
        f"{API}/privacy/customers/{lead['customer']['id']}", headers=shop.h
    )
    assert erased.status_code == 200

    events = {e["action"]: e for e in await trail(shop)}
    assert {
        "settings.updated",
        "telephony.consent_confirmed",
        "privacy.customer_erased",
    } <= events.keys()
    settings_event = events["settings.updated"]
    assert settings_event["metadata"] == {
        "fields": ["ai_enabled", "service_area"]
    }  # names, never values
    assert settings_event["actor_role"] == "owner" and settings_event["actor_user_id"]
    assert events["privacy.customer_erased"]["target_id"] == lead["customer"]["id"]
    assert events["privacy.customer_erased"]["metadata"]["leads"] == 1
    assert "Coimbatore" not in str(events) and "WhatsApp notice" not in str(
        events
    )  # no content, no free text


async def test_a_billing_change_is_recorded_after_the_provider_accepts_it_only(shop: Shop) -> None:
    # Razorpay is not configured in this fixture: the request fails, and a failed request leaves no entry.
    r = await shop.post("/billing/subscribe", {"plan": "growth"})
    assert r.status_code == 503
    assert [e for e in await trail(shop) if e["action"].startswith("billing.")] == []


async def test_a_failing_audit_write_never_undoes_the_action(shop: Shop, monkeypatch) -> None:  # type: ignore[no-untyped-def]
    def boom(*_a: object, **_k: object) -> None:
        raise RuntimeError("audit table unavailable")

    monkeypatch.setattr(audit_module, "AuditEvent", boom)
    r = await shop.client.patch(f"{API}/settings", json={"service_area": "Kochi"}, headers=shop.h)
    assert r.status_code == 200 and r.json()["service_area"] == "Kochi"  # the change stands


# ------------------------------------------------------------------------------------------- privacy


def test_metadata_is_small_and_never_carries_secret_looking_keys() -> None:
    cleaned = clean_metadata(
        {
            "plan": "growth",
            "count": 3,
            "ok": True,
            "fields": ["a", "b"],
            "password": "hunter2",
            "otp_code": "123456",
            "api_key": "k",
            "access_token": "t",
            "message_body": "hi",
            "long": "x" * 999,
            "nested": {"a": 1},
        }
    )
    assert cleaned == {
        "plan": "growth",
        "count": 3,
        "ok": True,
        "fields": ["a", "b"],
        "long": "x" * 200,
    }
    assert len(clean_metadata({f"k{i}": i for i in range(100)})) == 20


# ---------------------------------------------------------------------------------------- who can read


async def test_only_owners_and_admins_can_read_the_trail_and_only_their_own_business(
    shop: Shop, make_user, onboard, db
) -> None:  # type: ignore[no-untyped-def]
    await shop.client.patch(f"{API}/settings", json={"service_area": "Erode"}, headers=shop.h)

    agent = await make_user("agent")
    await add_member(db, shop.env.business_id, agent.id, "agent")
    r = await shop.client.get(f"{API}/audit", headers=agent.headers)
    assert r.status_code == 403  # a normal team member cannot read it

    rival = await make_user("rival")
    await onboard(rival, "Rival AC")
    theirs = (await shop.client.get(f"{API}/audit", headers=rival.headers)).json()
    assert theirs["total"] == 0  # another business's owner sees nothing of ours

    assert (await shop.client.get(f"{API}/audit")).status_code == 401
    for bad in ({"limit": 0}, {"limit": 500}, {"action": "DROP TABLE"}):
        assert (
            await shop.client.get(f"{API}/audit", params=bad, headers=shop.h)
        ).status_code == 422


async def test_the_trail_can_be_filtered_and_paged(shop: Shop) -> None:
    for area in ("A", "B", "C"):
        await shop.client.patch(f"{API}/settings", json={"service_area": area}, headers=shop.h)
    await shop.client.put(
        f"{API}/integrations/telephony/consent",
        json={"basis": "Callers hear a WhatsApp notice in the call flow"},
        headers=shop.h,
    )
    only_settings = await shop.get("/audit", action="settings.")
    assert only_settings["total"] == 3 and all(
        e["action"] == "settings.updated" for e in only_settings["items"]
    )
    page = await shop.get("/audit", limit=2, offset=0)
    assert len(page["items"]) == 2 and page["total"] == 4
    assert page["items"][0]["created_at"] >= page["items"][1]["created_at"]  # newest first


# ------------------------------------------------------------------------------- cannot be rewritten


async def test_a_recorded_event_cannot_be_edited(shop: Shop) -> None:
    await shop.client.patch(f"{API}/settings", json={"service_area": "Salem"}, headers=shop.h)
    async with shop.env.maker() as s:
        with pytest.raises(Exception, match="cannot be changed"):
            await s.execute(text("update audit_events set action = 'nothing.happened'"))
            await s.commit()
    assert len(await shop.rows(AuditEvent)) == 1


async def test_database_privileges_and_policies_protect_the_table(engine) -> None:  # type: ignore[no-untyped-def]
    async with engine.connect() as conn:
        rls = await conn.scalar(
            text("select relrowsecurity from pg_class where relname = 'audit_events'")
        )
        grants = (
            await conn.execute(
                text(
                    "select grantee, privilege_type from information_schema.role_table_grants "
                    "where table_name = 'audit_events' and grantee in ('anon', 'authenticated')"
                )
            )
        ).all()
    assert rls is True
    assert {g for g in grants if g[1] in ("INSERT", "UPDATE", "DELETE", "TRUNCATE")} == set()
    assert not any(g[0] == "anon" for g in grants)
