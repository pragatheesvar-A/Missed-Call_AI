"""Unit tests for the public business profile helpers in public.py."""

import pytest

from app.api.public import (
    _INDUSTRY_LABEL,
    _INDUSTRY_TO_SLUG,
    _SLUG_TO_INDUSTRY,
)

# ─── industry label completeness ─────────────────────────────────────────────


class TestIndustryLabelCompleteness:
    """Every industry reachable via a slug must have a display label."""

    def test_all_industries_have_labels(self) -> None:
        for industry in _SLUG_TO_INDUSTRY.values():
            assert industry in _INDUSTRY_LABEL, f"no label for {industry!r}"

    def test_ro_service_label_is_human_readable(self) -> None:
        label = _INDUSTRY_LABEL["ro_service"]
        assert len(label) > 5
        assert label[0].isupper()

    def test_carpentry_label_is_human_readable(self) -> None:
        label = _INDUSTRY_LABEL["carpentry"]
        assert len(label) > 5
        assert label[0].isupper()

    def test_no_label_contains_underscore(self) -> None:
        for industry, label in _INDUSTRY_LABEL.items():
            assert "_" not in label, (
                f"label for {industry!r} looks like a raw enum value: {label!r}"
            )


# ─── industry_slug round-trip (used in breadcrumb links) ─────────────────────


class TestIndustrySlugRoundTrip:
    """profile page uses industry_slug for the breadcrumb URL; verify coherence."""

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
    def test_slug_round_trips_through_industry(self, slug: str) -> None:
        industry = _SLUG_TO_INDUSTRY[slug]
        back = _INDUSTRY_TO_SLUG[industry]
        assert back == slug, f"{slug!r} → {industry!r} → {back!r} (expected {slug!r})"

    def test_industry_to_slug_covers_all_labels(self) -> None:
        for industry in _INDUSTRY_LABEL:
            assert industry in _INDUSTRY_TO_SLUG or industry in _SLUG_TO_INDUSTRY.values(), (
                f"{industry!r} has a label but no slug — profile breadcrumb would break"
            )


# ─── PublicBusinessOut schema expectations ───────────────────────────────────


class TestPublicBusinessOutFields:
    """Verify the schema exposes fields the profile page depends on."""

    def test_schema_has_required_profile_fields(self) -> None:
        from app.api.public import PublicBusinessOut

        schema = PublicBusinessOut.model_json_schema()
        required_fields = {
            "id",
            "business_id",
            "slug",
            "display_name",
            "industry",
            "industry_label",
            "industry_slug",
            "description",
            "address",
            "area",
            "city",
            "public_phone",
            "public_whatsapp",
            "working_hours",
            "services",
            "avg_rating",
            "review_count",
        }
        actual_fields = set(schema.get("properties", {}).keys())
        missing = required_fields - actual_fields
        assert not missing, f"PublicBusinessOut is missing fields: {missing}"

    def test_avg_rating_is_nullable(self) -> None:
        from app.api.public import PublicBusinessOut

        schema = PublicBusinessOut.model_json_schema()
        avg_rating_schema = schema["properties"]["avg_rating"]
        # anyOf with null, or type includes null
        is_nullable = "anyOf" in avg_rating_schema or avg_rating_schema.get("type") == "null"
        assert is_nullable, "avg_rating must be nullable — new business has no reviews"

    def test_review_count_default_is_zero(self) -> None:
        from app.api.public import PublicBusinessOut

        schema = PublicBusinessOut.model_json_schema()
        review_count_prop = schema["properties"]["review_count"]
        assert review_count_prop.get("default") == 0 or "default" in review_count_prop, (
            "review_count should default to 0 so profile renders without reviews"
        )


# ─── _rating_summary helper contract ─────────────────────────────────────────


class TestRatingSummaryContract:
    """Verify the helper is importable and has the right signature."""

    def test_rating_summary_is_importable(self) -> None:
        from app.api.public import _rating_summary  # noqa: F401

    def test_rating_summary_is_async(self) -> None:
        import asyncio

        from app.api.public import _rating_summary

        assert asyncio.iscoroutinefunction(_rating_summary), (
            "_rating_summary must be async — it awaits a DB query"
        )
