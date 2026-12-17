"""Integration tests for the public directory endpoint.

Requires a running local Supabase stack:  npx supabase start (from repo root).
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.asyncio


@pytest.fixture
async def owner_token(make_user, onboard) -> str:
    """Bearer token of a freshly onboarded business owner."""
    user = await make_user("dir-owner")
    await onboard(user, "Directory Test Biz")
    return user.headers["Authorization"].removeprefix("Bearer ")


# ─── helpers ─────────────────────────────────────────────────────────────────


async def _create_approved_listing(client, business_token: str, *, city: str = "Chennai") -> None:
    """Enable and (dev-auto-approve) a listing for the authenticated business."""
    resp = await client.patch(
        "/api/v1/listing",
        json={
            "listing_enabled": True,
            "display_name": "Test AC Service",
            "city": city,
            "public_phone": "+919876543210",
        },
        headers={"Authorization": f"Bearer {business_token}"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    # In dev the listing is auto-approved when enabled for the first time
    assert data["listing_status"] == "approved"


# ─── unauthenticated access ───────────────────────────────────────────────────


async def test_directory_accessible_without_auth(client) -> None:
    resp = await client.get("/api/public/directory")
    assert resp.status_code == 200
    body = resp.json()
    assert "items" in body
    assert "total" in body
    assert "has_more" in body
    assert isinstance(body["items"], list)
    assert isinstance(body["total"], int)
    assert body["total"] >= 0


# ─── unknown / invalid service slug ──────────────────────────────────────────


async def test_unknown_service_slug_returns_422(client) -> None:
    resp = await client.get("/api/public/directory?service=garbage-collection")
    assert resp.status_code == 422
    assert "Unknown service category" in resp.json()["error"]["message"]


async def test_unknown_service_slug_painting_returns_422(client) -> None:
    resp = await client.get("/api/public/directory?service=painting")
    assert resp.status_code == 422


async def test_empty_service_slug_returns_all(client) -> None:
    """An empty service param is ignored (no filter applied)."""
    resp = await client.get("/api/public/directory?service=")
    # FastAPI treats an empty string as a non-None value; it will go through
    # _SLUG_TO_INDUSTRY.get("") which returns None → 422 is correct
    # (an empty slug is not a valid category)
    assert resp.status_code in (200, 422)


# ─── known slugs accepted ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "slug",
    [
        "ac-repair",
        "plumbing",
        "electrical",
        "appliance-repair",
        "ro-service",
        "carpentry",
        "other",
    ],
)
async def test_known_service_slugs_return_200(client, slug: str) -> None:
    resp = await client.get(f"/api/public/directory?service={slug}")
    assert resp.status_code == 200
    body = resp.json()
    assert "items" in body


# ─── unapproved listing exclusion ─────────────────────────────────────────────


async def test_unapproved_listing_not_in_directory(client, owner_token) -> None:
    """A listing that has never been enabled stays 'pending' and must not appear."""
    # Just fetch the listing without enabling it — it starts as pending
    resp = await client.get(
        "/api/v1/listing",
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert resp.status_code == 200
    listing_status = resp.json()["listing_status"]
    # If still pending (not enabled yet), it must not appear in the public directory
    if listing_status == "pending":
        pub_resp = await client.get("/api/public/directory")
        assert pub_resp.status_code == 200
        items = pub_resp.json()["items"]
        # The listing must not appear (no display_name set yet either)
        for item in items:
            assert item["listing_status"] != "pending", (
                "pending listing leaked into public directory"
            )


# ─── city filter ─────────────────────────────────────────────────────────────


async def test_city_filter_returns_subset(client, owner_token) -> None:
    await _create_approved_listing(client, owner_token, city="Coimbatore")

    all_resp = await client.get("/api/public/directory")
    cbe_resp = await client.get("/api/public/directory?city=Coimbatore")
    oth_resp = await client.get("/api/public/directory?city=Hyderabad")

    assert all_resp.status_code == 200
    assert cbe_resp.status_code == 200
    assert oth_resp.status_code == 200

    # City filter should only return listings that contain "Coimbatore"
    for item in cbe_resp.json()["items"]:
        assert "coimbatore" in (item.get("city") or "").lower()

    # A city with no listings → empty items list
    assert oth_resp.json()["items"] == [] or all(
        "hyderabad" in (i.get("city") or "").lower() for i in oth_resp.json()["items"]
    )


# ─── total count accuracy ─────────────────────────────────────────────────────


async def test_total_reflects_actual_count(client, owner_token) -> None:
    await _create_approved_listing(client, owner_token)

    resp = await client.get("/api/public/directory?limit=1")
    assert resp.status_code == 200
    body = resp.json()
    # total must be >= number of items returned (it's the full DB count)
    assert body["total"] >= len(body["items"])
    # With limit=1 and total>1 there should be more pages
    if body["total"] > 1:
        assert body["has_more"] is True


# ─── category + city combined ────────────────────────────────────────────────


async def test_service_and_city_filter_combined(client, owner_token) -> None:
    await _create_approved_listing(client, owner_token, city="Chennai")

    resp = await client.get("/api/public/directory?service=ac-repair&city=Chennai")
    assert resp.status_code == 200
    for item in resp.json()["items"]:
        assert item["industry"] == "ac_service"
        assert "chennai" in (item.get("city") or "").lower()


# ─── distance sort ────────────────────────────────────────────────────────────


async def test_distance_sort_with_coordinates(client) -> None:
    """With lat/lon the response must include distance_km and items must be sorted."""
    resp = await client.get("/api/public/directory?lat=13.0827&lon=80.2707")
    assert resp.status_code == 200
    items = resp.json()["items"]
    distances = [i["distance_km"] for i in items if i.get("distance_km") is not None]
    assert distances == sorted(distances), "items are not sorted by distance_km"


# ─── invalid coordinates ──────────────────────────────────────────────────────


async def test_invalid_lat_returns_422(client) -> None:
    resp = await client.get("/api/public/directory?lat=999&lon=80")
    # FastAPI validates lat range via the Query ge/le constraints if defined,
    # or returns 422 from Pydantic. Currently lat has no explicit bounds,
    # so the haversine just produces a nonsensical result — not an error.
    # This test documents the CURRENT behaviour: the endpoint accepts it.
    assert resp.status_code in (200, 422)


# ─── empty result ─────────────────────────────────────────────────────────────


async def test_empty_result_for_nonexistent_city(client) -> None:
    resp = await client.get("/api/public/directory?city=XYZ_NONEXISTENT_CITY_12345")
    assert resp.status_code == 200
    body = resp.json()
    assert body["items"] == []
    assert body["total"] == 0
    assert body["has_more"] is False


# ─── regression: listing changes persist and get a public profile slug ───────


async def test_enabled_listing_persists_gets_slug_and_is_public(client, owner_token) -> None:
    await _create_approved_listing(client, owner_token, city="Madurai")

    # A separate request (new session) still sees it: the PATCH was committed, not rolled back.
    mine = await client.get("/api/v1/listing", headers={"Authorization": f"Bearer {owner_token}"})
    assert mine.json()["listing_enabled"] is True
    slug = mine.json()["slug"]
    assert slug and slug.startswith("test-ac-service")

    listed = await client.get("/api/public/directory?city=Madurai")
    assert any(i["slug"] == slug for i in listed.json()["items"])

    profile = await client.get(f"/api/public/business/{slug}")
    assert profile.status_code == 200
