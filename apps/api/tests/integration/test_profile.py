"""Integration tests for the public business profile endpoint.

Requires a running local Supabase stack:  npx supabase start (from repo root).
"""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.asyncio


# ─── helpers ─────────────────────────────────────────────────────────────────


async def _publish_listing(client, token: str, *, slug: str = "test-biz-profile") -> str:
    """Enable and approve a listing, return the slug."""
    resp = await client.patch(
        "/api/v1/listing",
        json={
            "listing_enabled": True,
            "display_name": "Test Profile Business",
            "city": "Chennai",
            "public_phone": "+919876543210",
            "slug": slug,
        },
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["listing_status"] == "approved"
    return data["slug"]


# ─── basic access ─────────────────────────────────────────────────────────────


async def test_profile_accessible_without_auth(client) -> None:
    """A 404 on an unknown slug is fine — the endpoint itself must be reachable."""
    resp = await client.get("/api/public/business/nonexistent-slug-xyz123")
    assert resp.status_code in (200, 404)


async def test_unknown_slug_returns_404(client) -> None:
    resp = await client.get("/api/public/business/definitely-not-a-real-slug-abc987")
    assert resp.status_code == 404
    assert "not found" in resp.json()["detail"].lower()


# ─── approved listing is accessible ──────────────────────────────────────────


async def test_approved_listing_returns_profile(client, owner_token) -> None:
    slug = await _publish_listing(client, owner_token)
    resp = await client.get(f"/api/public/business/{slug}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["display_name"] == "Test Profile Business"
    assert body["slug"] == slug
    assert body["city"] == "Chennai"
    assert "industry" in body
    assert "industry_label" in body
    assert "industry_slug" in body


async def test_profile_includes_contact_fields(client, owner_token) -> None:
    slug = await _publish_listing(client, owner_token)
    resp = await client.get(f"/api/public/business/{slug}")
    assert resp.status_code == 200
    body = resp.json()
    assert "public_phone" in body
    assert "public_whatsapp" in body


async def test_profile_avg_rating_is_none_when_no_reviews(client, owner_token) -> None:
    slug = await _publish_listing(client, owner_token)
    resp = await client.get(f"/api/public/business/{slug}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["avg_rating"] is None
    assert body["review_count"] == 0


# ─── unapproved / disabled listing not accessible ─────────────────────────────


async def test_unapproved_listing_returns_404(client, owner_token) -> None:
    """A listing that was never enabled (status=pending) must return 404."""
    # Fetch listing status without enabling it
    listing_resp = await client.get(
        "/api/v1/listing",
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert listing_resp.status_code == 200
    listing = listing_resp.json()

    if listing["listing_status"] == "pending" and listing.get("slug"):
        resp = await client.get(f"/api/public/business/{listing['slug']}")
        assert resp.status_code == 404, (
            "pending listing should not be accessible via public profile"
        )


# ─── review sub-resource ──────────────────────────────────────────────────────


async def test_reviews_endpoint_accessible(client, owner_token) -> None:
    slug = await _publish_listing(client, owner_token)
    resp = await client.get(f"/api/public/business/{slug}/reviews")
    assert resp.status_code == 200
    body = resp.json()
    assert "items" in body
    assert "avg_rating" in body
    assert "count" in body
    assert isinstance(body["items"], list)
    assert body["count"] == 0  # no reviews seeded
    assert body["avg_rating"] is None


async def test_reviews_for_unknown_slug_returns_404(client) -> None:
    resp = await client.get("/api/public/business/no-such-slug-xyz/reviews")
    assert resp.status_code == 404


# ─── industry_slug in profile response ───────────────────────────────────────


async def test_profile_industry_slug_matches_slug_map(client, owner_token) -> None:
    from app.api.public import _INDUSTRY_TO_SLUG

    slug = await _publish_listing(client, owner_token)
    resp = await client.get(f"/api/public/business/{slug}")
    assert resp.status_code == 200
    body = resp.json()
    industry = body["industry"]
    expected_slug = _INDUSTRY_TO_SLUG.get(industry, "other")
    assert body["industry_slug"] == expected_slug, (
        f"industry_slug mismatch: got {body['industry_slug']!r}, "
        f"expected {expected_slug!r} for industry {industry!r}"
    )
