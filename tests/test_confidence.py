"""Confidence score deductions for DO age, match tier, and distance."""

from datetime import date

from core.confidence import confidence_label, confidence_score

TODAY = date(2026, 12, 27)


def test_perfect_street_match_is_100():
    assert confidence_score("street", 2026, True, 0, TODAY) == 100


def test_do_age_caps_at_45():
    assert confidence_score("street", 2010, True, 0, TODAY) == 55
    assert confidence_score("street", 2010, False, 0, TODAY) == 55


def test_match_tier_and_class_fallback():
    assert confidence_score("municipality", 2026, True, 0, TODAY, class_fallback=True) == 75
    assert confidence_score("zone_label", 2022, True, 20, TODAY) < confidence_score("barangay", 2022, True, 20, TODAY)


def test_static_fallback_far_away_is_zero():
    assert confidence_score("static_fallback", None, False, 100, TODAY) == 0


def test_distance_penalty_matches_readme():
    bir_near = confidence_score("street", 2026, True, 8, TODAY)
    bir_far = confidence_score("street", 2026, True, 10, TODAY)
    fallback_near = confidence_score("static_fallback", None, False, 0, TODAY)
    fallback_10km = confidence_score("static_fallback", None, False, 10, TODAY)
    assert bir_near == 100
    assert bir_far == 99
    assert fallback_near == 30
    assert fallback_10km == 20


def test_labels():
    assert confidence_label(70) == "high"
    assert confidence_label(45) == "medium"
    assert confidence_label(44) == "low"
