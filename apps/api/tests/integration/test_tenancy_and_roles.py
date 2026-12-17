"""Cross-tenant isolation and role enforcement — the most security-critical behaviour."""

import uuid

import httpx

from tests.factories import add_member, make_lead

API = "/api/v1"
CHAT = (("ai", "Hello"), ("customer", "Hi there"))


async def test_users_only_see_their_own_business_data(
    client: httpx.AsyncClient, make_user, onboard, db
) -> None:  # type: ignore[no-untyped-def]
    a, b = await make_user("a"), await make_user("b")
    biz_a, biz_b = await onboard(a, "A"), await onboard(b, "B")
    lead_a = await make_lead(db, biz_a["id"], phone="+15550100001", unread=1, messages=CHAT)
    lead_b = await make_lead(db, biz_b["id"], phone="+15550100002", unread=1, messages=CHAT)

    leads_a = (await client.get(f"{API}/leads", headers=a.headers)).json()
    assert [item["id"] for item in leads_a["items"]] == [str(lead_a.id)]
    assert leads_a["total"] == 1

    convs_a = (await client.get(f"{API}/conversations", headers=a.headers)).json()
    assert convs_a["total"] == 1

    summary_b = (await client.get(f"{API}/dashboard/summary", headers=b.headers)).json()
    assert summary_b["total_leads"] == 1
    assert summary_b["recent_leads"][0]["id"] == str(lead_b.id)


async def test_other_tenants_ids_are_404_not_403(
    client: httpx.AsyncClient, make_user, onboard, db
) -> None:  # type: ignore[no-untyped-def]
    a, b = await make_user("a"), await make_user("b")
    biz_a, biz_b = await onboard(a, "A"), await onboard(b, "B")
    lead_b = await make_lead(db, biz_b["id"], messages=CHAT)
    conv_id = (await client.get(f"{API}/conversations", headers=b.headers)).json()["items"][0]["id"]

    assert (await client.get(f"{API}/leads/{lead_b.id}", headers=a.headers)).status_code == 404
    assert (
        await client.patch(f"{API}/leads/{lead_b.id}", json={"status": "lost"}, headers=a.headers)
    ).status_code == 404
    assert (
        await client.get(f"{API}/conversations/{conv_id}", headers=a.headers)
    ).status_code == 404
    assert (
        await client.get(f"{API}/conversations/{conv_id}/messages", headers=a.headers)
    ).status_code == 404
    assert (
        await client.post(f"{API}/conversations/{conv_id}/read", headers=a.headers)
    ).status_code == 404
    # ...and B's lead is untouched.
    assert (await client.get(f"{API}/leads/{lead_b.id}", headers=b.headers)).json()[
        "status"
    ] == "new"
    assert biz_a["id"] != biz_b["id"]


async def test_business_header_must_match_a_membership(
    client: httpx.AsyncClient, make_user, onboard
) -> None:  # type: ignore[no-untyped-def]
    a, b = await make_user("a"), await make_user("b")
    await onboard(a, "A")
    biz_b = await onboard(b, "B")
    resp = await client.get(f"{API}/leads", headers={**a.headers, "X-Business-Id": biz_b["id"]})
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "forbidden_business"
    random = await client.get(
        f"{API}/leads", headers={**a.headers, "X-Business-Id": str(uuid.uuid4())}
    )
    assert random.status_code == 403
    assert (
        await client.get(f"{API}/leads", headers={**a.headers, "X-Business-Id": "nope"})
    ).status_code == 422


async def test_agents_can_read_but_not_change_settings(
    client: httpx.AsyncClient, make_user, onboard, db
) -> None:  # type: ignore[no-untyped-def]
    owner, agent = await make_user("owner"), await make_user("agent")
    biz = await onboard(owner)
    await add_member(db, uuid.UUID(biz["id"]), agent.id, "agent")

    assert (await client.get(f"{API}/settings", headers=agent.headers)).status_code == 200
    assert (await client.get(f"{API}/businesses/current", headers=agent.headers)).status_code == 200
    denied = await client.patch(
        f"{API}/settings", json={"ai_enabled": False}, headers=agent.headers
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "insufficient_role"
    assert (
        await client.patch(f"{API}/businesses/current", json={"name": "Hax"}, headers=agent.headers)
    ).status_code == 403
    assert (
        await client.post(f"{API}/dev/seed-demo-data", headers=agent.headers)
    ).status_code == 403
    # ...and nothing changed
    assert (await client.get(f"{API}/settings", headers=owner.headers)).json()["ai_enabled"] is True


async def test_admins_can_change_settings(
    client: httpx.AsyncClient, make_user, onboard, db
) -> None:  # type: ignore[no-untyped-def]
    owner, admin = await make_user("owner"), await make_user("admin")
    biz = await onboard(owner)
    await add_member(db, uuid.UUID(biz["id"]), admin.id, "admin")
    resp = await client.patch(f"{API}/settings", json={"ai_enabled": False}, headers=admin.headers)
    assert resp.status_code == 200
    assert resp.json()["ai_enabled"] is False


async def test_agents_can_work_leads_and_conversations(
    client: httpx.AsyncClient, make_user, onboard, db
) -> None:  # type: ignore[no-untyped-def]
    owner, agent = await make_user("owner"), await make_user("agent")
    biz = await onboard(owner)
    await add_member(db, uuid.UUID(biz["id"]), agent.id, "agent")
    lead = await make_lead(db, biz["id"], messages=CHAT, unread=2)

    assert (
        await client.patch(
            f"{API}/leads/{lead.id}", json={"status": "contacted"}, headers=agent.headers
        )
    ).status_code == 200
    conv_id = (await client.get(f"{API}/conversations", headers=agent.headers)).json()["items"][0][
        "id"
    ]
    assert (
        await client.post(f"{API}/conversations/{conv_id}/read", headers=agent.headers)
    ).status_code == 204


async def test_removed_members_lose_access_immediately(
    client: httpx.AsyncClient, make_user, onboard, db
) -> None:  # type: ignore[no-untyped-def]
    from sqlalchemy import text

    owner, agent = await make_user("owner"), await make_user("agent")
    biz = await onboard(owner)
    await add_member(db, uuid.UUID(biz["id"]), agent.id, "agent")
    assert (await client.get(f"{API}/leads", headers=agent.headers)).status_code == 200
    await db.execute(text("delete from business_members where user_id = :u"), {"u": agent.id})
    await db.commit()
    assert (await client.get(f"{API}/leads", headers=agent.headers)).status_code == 403


async def test_suspended_business_is_inaccessible(
    client: httpx.AsyncClient, make_user, onboard, db
) -> None:  # type: ignore[no-untyped-def]
    from sqlalchemy import text

    owner = await make_user("owner")
    biz = await onboard(owner)
    await db.execute(
        text("update businesses set status='suspended' where id = :i"), {"i": uuid.UUID(biz["id"])}
    )
    await db.commit()
    assert (await client.get(f"{API}/leads", headers=owner.headers)).status_code == 403
