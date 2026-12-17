import uuid
from datetime import UTC, datetime, timedelta

import httpx

from app.db.models import Customer
from tests.factories import add_member, make_lead

API = "/api/v1"


async def _setup(make_user, onboard):  # type: ignore[no-untyped-def]
    owner = await make_user("owner")
    biz = await onboard(owner)
    return owner, biz


async def test_list_pagination_order_and_total(
    client: httpx.AsyncClient, make_user, onboard, db
) -> None:  # type: ignore[no-untyped-def]
    owner, biz = await _setup(make_user, onboard)
    now = datetime.now(UTC)
    for i in range(7):
        await make_lead(
            db, biz["id"], phone=f"+1555010{i:04d}", created_at=now - timedelta(hours=i)
        )

    page1 = (await client.get(f"{API}/leads?limit=3", headers=owner.headers)).json()
    page3 = (await client.get(f"{API}/leads?limit=3&offset=6", headers=owner.headers)).json()
    assert page1["total"] == 7 and len(page1["items"]) == 3
    assert len(page3["items"]) == 1
    created = [item["created_at"] for item in page1["items"]]
    assert created == sorted(created, reverse=True)  # newest first
    assert page1["items"][0]["customer"]["phone"] == "+15550100000"


async def test_filters_and_search(client: httpx.AsyncClient, make_user, onboard, db) -> None:  # type: ignore[no-untyped-def]
    owner, biz = await _setup(make_user, onboard)
    await make_lead(
        db,
        biz["id"],
        phone="+15550100001",
        status="qualified",
        qualification_status="qualified",
        service_type="AC repair",
        customer_name="Priya",
    )
    await make_lead(
        db, biz["id"], phone="+15550100002", status="lost", service_type="Plumbing 100% leak"
    )
    await make_lead(db, biz["id"], phone="+15550100003", status="new")

    def ids(resp: httpx.Response) -> int:
        return resp.json()["total"]  # type: ignore[no-any-return]

    h = owner.headers
    assert ids(await client.get(f"{API}/leads?status=lost", headers=h)) == 1
    assert ids(await client.get(f"{API}/leads?qualification_status=qualified", headers=h)) == 1
    assert ids(await client.get(f"{API}/leads?q=priya", headers=h)) == 1
    assert ids(await client.get(f"{API}/leads?q=0100002", headers=h)) == 1  # phone search
    assert (
        ids(await client.get(f"{API}/leads?q=100%25", headers=h)) == 1
    )  # literal '%', not a wildcard
    assert (
        ids(await client.get(f"{API}/leads?q=%25", headers=h)) == 1
    )  # ...matches only the one containing '%'
    assert ids(await client.get(f"{API}/leads?q=zzz", headers=h)) == 0


async def test_invalid_query_params(client: httpx.AsyncClient, make_user, onboard) -> None:  # type: ignore[no-untyped-def]
    owner, _ = await _setup(make_user, onboard)
    for qs in ("limit=0", "limit=101", "offset=-1", "status=bogus", "q=" + "x" * 101):
        assert (await client.get(f"{API}/leads?{qs}", headers=owner.headers)).status_code == 422, qs


async def test_get_lead_includes_customer_and_conversation(
    client: httpx.AsyncClient, make_user, onboard, db
) -> None:  # type: ignore[no-untyped-def]
    owner, biz = await _setup(make_user, onboard)
    lead = await make_lead(db, biz["id"], messages=(("ai", "hi"),))
    body = (await client.get(f"{API}/leads/{lead.id}", headers=owner.headers)).json()
    assert body["customer"]["phone"] == "+15550100001"
    assert body["conversation_id"] is not None
    assert (
        await client.get(f"{API}/leads/{uuid.uuid4()}", headers=owner.headers)
    ).status_code == 404
    assert (await client.get(f"{API}/leads/not-a-uuid", headers=owner.headers)).status_code == 422


async def test_lead_without_conversation_has_null_conversation_id(
    client: httpx.AsyncClient, make_user, onboard, db
) -> None:  # type: ignore[no-untyped-def]
    owner, biz = await _setup(make_user, onboard)
    lead = await make_lead(db, biz["id"], with_conversation=False)
    assert (await client.get(f"{API}/leads/{lead.id}", headers=owner.headers)).json()[
        "conversation_id"
    ] is None


async def test_status_changes_maintain_timestamps(
    client: httpx.AsyncClient, make_user, onboard, db
) -> None:  # type: ignore[no-untyped-def]
    owner, biz = await _setup(make_user, onboard)
    lead = await make_lead(db, biz["id"])
    url = f"{API}/leads/{lead.id}"

    q = (await client.patch(url, json={"status": "qualified"}, headers=owner.headers)).json()
    assert q["status"] == "qualified" and q["qualified_at"] and q["closed_at"] is None
    # a manual status edit does not fake a rules-based qualification
    assert q["qualification_status"] == "pending"

    lost = (await client.patch(url, json={"status": "lost"}, headers=owner.headers)).json()
    assert lost["closed_at"] is not None

    reopened = (await client.patch(url, json={"status": "contacted"}, headers=owner.headers)).json()
    assert reopened["closed_at"] is None
    assert reopened["updated_at"] >= lost["updated_at"]


async def test_edit_lead_fields_and_clear_them(
    client: httpx.AsyncClient, make_user, onboard, db
) -> None:  # type: ignore[no-untyped-def]
    owner, biz = await _setup(make_user, onboard)
    lead = await make_lead(db, biz["id"])
    url = f"{API}/leads/{lead.id}"
    resp = await client.patch(
        url,
        json={
            "customer_name": "Asha",
            "service_type": "Fan repair",
            "location": "HSR Layout",
            "preferred_date": "2026-10-01",
            "preferred_time": "morning",
        },
        headers=owner.headers,
    )
    assert resp.status_code == 200
    assert resp.json()["preferred_date"] == "2026-10-01"
    cleared = await client.patch(url, json={"location": None}, headers=owner.headers)
    assert cleared.json()["location"] is None
    assert cleared.json()["customer_name"] == "Asha"  # untouched fields survive


async def test_patch_rejects_bad_input(client: httpx.AsyncClient, make_user, onboard, db) -> None:  # type: ignore[no-untyped-def]
    owner, biz = await _setup(make_user, onboard)
    lead = await make_lead(db, biz["id"])
    url = f"{API}/leads/{lead.id}"
    for body in (
        {"status": "bogus"},
        {"status": None},
        {"customer_name": "x" * 201},
        {"preferred_date": "tomorrow"},
        {"business_id": str(uuid.uuid4())},  # cannot move a lead between tenants
        {"qualification_score": 100},  # not writable by users
    ):
        assert (await client.patch(url, json=body, headers=owner.headers)).status_code == 422, body


async def test_reopening_a_lead_cannot_create_two_open_leads_for_one_customer(  # type: ignore[no-untyped-def]
    client: httpx.AsyncClient, make_user, onboard, db
) -> None:
    owner, biz = await _setup(make_user, onboard)
    old = await make_lead(db, biz["id"], status="lost")
    await make_lead(db, biz["id"], status="new", customer_id=old.customer_id)
    resp = await client.patch(
        f"{API}/leads/{old.id}", json={"status": "contacted"}, headers=owner.headers
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "open_lead_exists"
    # the failed update rolled back cleanly
    assert (await client.get(f"{API}/leads/{old.id}", headers=owner.headers)).json()[
        "status"
    ] == "lost"


async def test_assignment_only_to_members(
    client: httpx.AsyncClient, make_user, onboard, db
) -> None:  # type: ignore[no-untyped-def]
    owner, biz = await _setup(make_user, onboard)
    agent, outsider = await make_user("agent"), await make_user("outsider")
    await add_member(db, uuid.UUID(biz["id"]), agent.id, "agent")
    lead = await make_lead(db, biz["id"])
    url = f"{API}/leads/{lead.id}"

    ok = await client.patch(url, json={"assigned_to": str(agent.id)}, headers=owner.headers)
    assert ok.status_code == 200 and ok.json()["assigned_to"] == str(agent.id)
    bad = await client.patch(url, json={"assigned_to": str(outsider.id)}, headers=owner.headers)
    assert bad.status_code == 409 and bad.json()["error"]["code"] == "invalid_assignee"
    unassigned = await client.patch(url, json={"assigned_to": None}, headers=owner.headers)
    assert unassigned.json()["assigned_to"] is None


async def test_database_enforces_customer_uniqueness(db, make_user, onboard, client) -> None:  # type: ignore[no-untyped-def]
    import pytest
    from sqlalchemy.exc import IntegrityError

    owner, biz = await _setup(make_user, onboard)
    db.add(Customer(business_id=uuid.UUID(biz["id"]), phone="+15550109999"))
    await db.commit()
    db.add(Customer(business_id=uuid.UUID(biz["id"]), phone="+15550109999"))
    with pytest.raises(IntegrityError):
        await db.commit()
    await db.rollback()
