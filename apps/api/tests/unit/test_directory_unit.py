"""Unit tests for the public directory slug mapping and helper functions."""

import pytest

from app.api.public import (
    _INDUSTRY_LABEL,
    _INDUSTRY_TO_SLUG,
    _SLUG_TO_INDUSTRY,
    _haversine_km,
)

# ─── slug mapping ────────────────────────────────────────────────────────────


class TestSlugToIndustry:
    def test_ac_repair_maps_to_ac_service(self) -> None:
        assert _SLUG_TO_INDUSTRY["ac-repair"] == "ac_service"

    def test_plumbing_maps_to_plumbing(self) -> None:
        assert _SLUG_TO_INDUSTRY["plumbing"] == "plumbing"

    def test_electrical_maps_to_electrical(self) -> None:
        assert _SLUG_TO_INDUSTRY["electrical"] == "electrical"

    def test_appliance_repair_maps_to_appliance_repair(self) -> None:
        assert _SLUG_TO_INDUSTRY["appliance-repair"] == "appliance_repair"

    def test_ro_service_maps_to_ro_service(self) -> None:
        assert _SLUG_TO_INDUSTRY["ro-service"] == "ro_service"

    def test_carpentry_maps_to_carpentry(self) -> None:
        assert _SLUG_TO_INDUSTRY["carpentry"] == "carpentry"

    def test_other_maps_to_other(self) -> None:
        assert _SLUG_TO_INDUSTRY["other"] == "other"

    def test_unknown_slug_not_in_map(self) -> None:
        assert _SLUG_TO_INDUSTRY.get("garbage-collection") is None
        assert _SLUG_TO_INDUSTRY.get("painting") is None
        assert _SLUG_TO_INDUSTRY.get("") is None

    def test_all_industry_values_are_unique(self) -> None:
        values = list(_SLUG_TO_INDUSTRY.values())
        assert len(values) == len(set(values)), "duplicate industry values in _SLUG_TO_INDUSTRY"

    def test_all_slugs_are_lowercase_hyphenated(self) -> None:
        for slug in _SLUG_TO_INDUSTRY:
            assert slug == slug.lower(), f"slug {slug!r} is not lowercase"
            assert " " not in slug, f"slug {slug!r} contains a space"


# ─── reverse mapping ─────────────────────────────────────────────────────────


class TestIndustryToSlug:
    def test_ac_service_maps_back_to_ac_repair(self) -> None:
        assert _INDUSTRY_TO_SLUG["ac_service"] == "ac-repair"

    def test_plumbing_maps_back_to_plumbing(self) -> None:
        assert _INDUSTRY_TO_SLUG["plumbing"] == "plumbing"

    def test_electrical_maps_back_to_electrical(self) -> None:
        assert _INDUSTRY_TO_SLUG["electrical"] == "electrical"

    def test_appliance_repair_maps_back_to_appliance_repair(self) -> None:
        assert _INDUSTRY_TO_SLUG["appliance_repair"] == "appliance-repair"

    def test_ro_service_maps_back_to_ro_service(self) -> None:
        assert _INDUSTRY_TO_SLUG["ro_service"] == "ro-service"

    def test_carpentry_maps_back_to_carpentry(self) -> None:
        assert _INDUSTRY_TO_SLUG["carpentry"] == "carpentry"

    def test_other_maps_back_to_other(self) -> None:
        assert _INDUSTRY_TO_SLUG["other"] == "other"

    def test_slug_and_reverse_are_inverses(self) -> None:
        for slug, industry in _SLUG_TO_INDUSTRY.items():
            assert _INDUSTRY_TO_SLUG[industry] == slug, (
                f"round-trip failed: slug {slug!r} → industry {industry!r} "
                f"→ {_INDUSTRY_TO_SLUG.get(industry)!r}"
            )


# ─── industry labels ─────────────────────────────────────────────────────────


class TestIndustryLabel:
    def test_all_mapped_industries_have_a_label(self) -> None:
        for industry in _SLUG_TO_INDUSTRY.values():
            assert industry in _INDUSTRY_LABEL, f"no label for industry {industry!r}"

    def test_ac_service_label(self) -> None:
        assert "AC" in _INDUSTRY_LABEL["ac_service"]

    def test_ro_service_label(self) -> None:
        label = _INDUSTRY_LABEL["ro_service"]
        assert "RO" in label or "Water" in label or "Purifier" in label

    def test_carpentry_label(self) -> None:
        label = _INDUSTRY_LABEL["carpentry"]
        assert "Carpentry" in label or "Woodwork" in label

    def test_labels_are_non_empty_strings(self) -> None:
        for industry, label in _INDUSTRY_LABEL.items():
            assert isinstance(label, str) and label.strip(), (
                f"label for {industry!r} is empty or not a string"
            )


# ─── haversine distance ───────────────────────────────────────────────────────


class TestHaversine:
    def test_same_point_is_zero(self) -> None:
        assert _haversine_km(13.0827, 80.2707, 13.0827, 80.2707) == pytest.approx(0.0, abs=1e-6)

    def test_chennai_to_coimbatore_approx_427km(self) -> None:
        # Chennai (13.08, 80.27) → Coimbatore (11.01, 76.96); actual ~427 km
        d = _haversine_km(13.0827, 80.2707, 11.0168, 76.9558)
        assert 400 < d < 460, f"expected ~427 km, got {d:.1f}"

    def test_nearby_points_short_distance(self) -> None:
        # Two points ~1 km apart in Chennai
        d = _haversine_km(13.0827, 80.2707, 13.0917, 80.2707)
        assert 0.5 < d < 2.0, f"expected ~1 km, got {d:.1f}"

    def test_north_south_symmetry(self) -> None:
        d1 = _haversine_km(10.0, 80.0, 11.0, 80.0)
        d2 = _haversine_km(11.0, 80.0, 10.0, 80.0)
        assert d1 == pytest.approx(d2, rel=1e-9)

    def test_returns_float(self) -> None:
        result = _haversine_km(0.0, 0.0, 1.0, 1.0)
        assert isinstance(result, float)

    def test_invalid_coords_do_not_raise(self) -> None:
        # Edge-case: poles and the antimeridian
        _haversine_km(90.0, 180.0, -90.0, -180.0)

    def test_result_is_non_negative(self) -> None:
        for lat1, lon1, lat2, lon2 in [
            (0.0, 0.0, 0.0, 0.0),
            (10.0, 10.0, 20.0, 20.0),
            (-10.0, -10.0, -20.0, -20.0),
        ]:
            assert _haversine_km(lat1, lon1, lat2, lon2) >= 0.0


# ─── slug consistency with DB CHECK constraint ───────────────────────────────

DB_CONSTRAINT_INDUSTRIES = {"ac_service", "plumbing", "electrical", "appliance_repair", "other"}
MIGRATION_PENDING_INDUSTRIES = {"ro_service", "carpentry"}


class TestMigrationStatus:
    """Document which industries need a DB migration before businesses can use them."""

    def test_live_industries_covered_by_slug_map(self) -> None:
        mapped = set(_SLUG_TO_INDUSTRY.values())
        for industry in DB_CONSTRAINT_INDUSTRIES:
            assert industry in mapped, (
                f"live industry {industry!r} not covered by _SLUG_TO_INDUSTRY"
            )

    def test_migration_pending_industries_in_slug_map(self) -> None:
        mapped = set(_SLUG_TO_INDUSTRY.values())
        for industry in MIGRATION_PENDING_INDUSTRIES:
            assert industry in mapped, (
                f"pending industry {industry!r} should have a slug reserved for future use"
            )

    def test_migration_pending_industries_have_labels(self) -> None:
        for industry in MIGRATION_PENDING_INDUSTRIES:
            assert industry in _INDUSTRY_LABEL, (
                f"pending industry {industry!r} needs a label for when it goes live"
            )
