"""Customer profile API — GET /api/v1/customer/profile, PATCH /api/v1/customer/profile.

Security properties tested:
- Unauthenticated requests are rejected (401).
- A customer can only read and update their own profile (no IDOR).
- Protected fields (user_id, id) cannot be injected via the request body.
- Fields are validated: max lengths enforced, extraneous keys ignored.
- A missing profile is 404, not a server error or another user's data.
- Upsert is idempotent: PATCHing twice yields the second values.
- Owner routes remain inaccessible to customers with no business membership.
"""

import uuid

import httpx
import pytest

API = "/api/v1"


# ──────────────────────────────────────────────────────────────── helpers ──


@pytest.fixture
async def customer(make_user):  # type: ignore[no-untyped-def]
    """A signed-up customer (Supabase user, no business membership)."""
    return await make_user("customer")


@pytest.fixture
async def other_customer(make_user):  # type: ignore[no-untyped-def]
    return await make_user("other")


# ──────────────────────────────────────── unauthenticated access ──────────


async def test_get_profile_requires_auth(client: httpx.AsyncClient) -> None:
    resp = await client.get(f"{API}/customer/profile")
    assert resp.status_code == 401


async def test_patch_profile_requires_auth(client: httpx.AsyncClient) -> None:
    resp = await client.patch(f"{API}/customer/profile", json={"display_name": "X"})
    assert resp.status_code == 401


# ──────────────────────────────────────── missing profile ────────────────


async def test_get_profile_returns_404_when_no_profile_exists(
    client: httpx.AsyncClient, customer
) -> None:
    resp = await client.get(f"{API}/customer/profile", headers=customer.headers)
    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "not_found"


# ──────────────────────────────────────── create + read round-trip ────────


async def test_patch_creates_profile_and_get_returns_it(
    client: httpx.AsyncClient, customer
) -> None:
    patch_resp = await client.patch(
        f"{API}/customer/profile",
        json={"display_name": "Priya", "location_city": "Coimbatore", "location_area": "RS Puram"},
        headers=customer.headers,
    )
    assert patch_resp.status_code == 200
    body = patch_resp.json()
    assert body["display_name"] == "Priya"
    assert body["location_city"] == "Coimbatore"
    assert body["location_area"] == "RS Puram"
    assert body["user_id"] == str(customer.id)

    get_resp = await client.get(f"{API}/customer/profile", headers=customer.headers)
    assert get_resp.status_code == 200
    assert get_resp.json()["display_name"] == "Priya"


async def test_patch_updates_existing_profile(client: httpx.AsyncClient, customer) -> None:
    await client.patch(
        f"{API}/customer/profile",
        json={"display_name": "Priya", "location_city": "Coimbatore"},
        headers=customer.headers,
    )
    resp2 = await client.patch(
        f"{API}/customer/profile",
        json={"display_name": "Priya S", "location_city": "Chennai"},
        headers=customer.headers,
    )
    assert resp2.status_code == 200
    assert resp2.json()["display_name"] == "Priya S"
    assert resp2.json()["location_city"] == "Chennai"
    # Fields not in this PATCH payload keep their previous value
    assert resp2.json()["user_id"] == str(customer.id)


async def test_patch_partial_update_leaves_other_fields_unchanged(
    client: httpx.AsyncClient, customer
) -> None:
    await client.patch(
        f"{API}/customer/profile",
        json={"display_name": "Ravi", "location_city": "Madurai"},
        headers=customer.headers,
    )
    await client.patch(
        f"{API}/customer/profile",
        json={"location_area": "Anna Nagar"},
        headers=customer.headers,
    )
    get = await client.get(f"{API}/customer/profile", headers=customer.headers)
    assert get.json()["display_name"] == "Ravi"
    assert get.json()["location_city"] == "Madurai"
    assert get.json()["location_area"] == "Anna Nagar"


# ──────────────────────────────────────── ownership / IDOR ───────────────


async def test_customer_cannot_read_another_customers_profile(
    client: httpx.AsyncClient, customer, other_customer
) -> None:
    # Create a profile for other_customer.
    await client.patch(
        f"{API}/customer/profile",
        json={"display_name": "Other Person", "location_city": "Mumbai"},
        headers=other_customer.headers,
    )
    # customer gets their own 404 — they cannot see other_customer's data.
    resp = await client.get(f"{API}/customer/profile", headers=customer.headers)
    assert resp.status_code == 404


async def test_customer_cannot_overwrite_another_customers_profile(
    client: httpx.AsyncClient, customer, other_customer
) -> None:
    # Create other_customer's profile first.
    await client.patch(
        f"{API}/customer/profile",
        json={"display_name": "Original", "location_city": "Delhi"},
        headers=other_customer.headers,
    )
    # Attempt injection: customer tries to set user_id to other_customer's id.
    resp = await client.patch(
        f"{API}/customer/profile",
        json={"display_name": "Hijacked", "user_id": str(other_customer.id)},
        headers=customer.headers,
    )
    # The request is accepted (200) but user_id is taken from the token, not the body.
    assert resp.status_code == 200
    assert resp.json()["user_id"] == str(customer.id)

    # other_customer's profile is still intact.
    other_resp = await client.get(f"{API}/customer/profile", headers=other_customer.headers)
    assert other_resp.status_code == 200
    assert other_resp.json()["display_name"] == "Original"
    assert other_resp.json()["user_id"] == str(other_customer.id)


# ──────────────────────────────────────── field validation ───────────────


async def test_display_name_too_long_is_rejected(client: httpx.AsyncClient, customer) -> None:
    resp = await client.patch(
        f"{API}/customer/profile",
        json={"display_name": "A" * 201},
        headers=customer.headers,
    )
    assert resp.status_code == 422


async def test_location_city_too_long_is_rejected(client: httpx.AsyncClient, customer) -> None:
    resp = await client.patch(
        f"{API}/customer/profile",
        json={"location_city": "X" * 101},
        headers=customer.headers,
    )
    assert resp.status_code == 422


async def test_location_area_too_long_is_rejected(client: httpx.AsyncClient, customer) -> None:
    resp = await client.patch(
        f"{API}/customer/profile",
        json={"location_area": "Y" * 101},
        headers=customer.headers,
    )
    assert resp.status_code == 422


async def test_extraneous_fields_are_ignored(client: httpx.AsyncClient, customer) -> None:
    resp = await client.patch(
        f"{API}/customer/profile",
        json={"display_name": "Kiran", "role": "admin", "is_god": True},
        headers=customer.headers,
    )
    assert resp.status_code == 200
    assert resp.json()["display_name"] == "Kiran"
    assert "role" not in resp.json()
    assert "is_god" not in resp.json()


async def test_patch_with_empty_body_creates_profile_with_nulls(
    client: httpx.AsyncClient, customer
) -> None:
    resp = await client.patch(
        f"{API}/customer/profile",
        json={},
        headers=customer.headers,
    )
    assert resp.status_code == 200
    assert resp.json()["display_name"] is None
    assert resp.json()["location_city"] is None


# ──────────────────────────────────────── cross-role security ────────────


async def test_customer_without_business_cannot_access_owner_leads(
    client: httpx.AsyncClient, customer
) -> None:
    """A customer with no business membership gets 403, not 200, on owner-only routes."""
    resp = await client.get(f"{API}/leads", headers=customer.headers)
    assert resp.status_code == 403


async def test_customer_without_business_cannot_access_me_memberships_with_business(
    client: httpx.AsyncClient, customer
) -> None:
    """/me works (returns empty memberships); customer cannot be confused for a business owner."""
    resp = await client.get(f"{API}/me", headers=customer.headers)
    assert resp.status_code == 200
    assert resp.json()["memberships"] == []


async def test_public_directory_accessible_without_auth(
    client: httpx.AsyncClient,
) -> None:
    resp = await client.get("/api/public/directory")
    assert resp.status_code == 200
    data = resp.json()
    assert "items" in data


# ──────────────────────────────────────── response shape ────────────────


async def test_profile_response_never_leaks_internal_fields(
    client: httpx.AsyncClient, customer
) -> None:
    await client.patch(
        f"{API}/customer/profile",
        json={"display_name": "Meena"},
        headers=customer.headers,
    )
    resp = await client.get(f"{API}/customer/profile", headers=customer.headers)
    body = resp.json()
    # Response contains expected public fields
    assert "id" in body
    assert "user_id" in body
    assert "display_name" in body
    assert "location_city" in body
    assert "location_area" in body
    # No internal implementation details
    assert "password" not in body
    assert "hashed" not in str(body).lower()


async def test_profile_ids_are_uuids(client: httpx.AsyncClient, customer) -> None:
    await client.patch(
        f"{API}/customer/profile",
        json={"display_name": "UUID test"},
        headers=customer.headers,
    )
    resp = await client.get(f"{API}/customer/profile", headers=customer.headers)
    body = resp.json()
    uuid.UUID(body["id"])  # raises ValueError if not a valid UUID
    uuid.UUID(body["user_id"])
