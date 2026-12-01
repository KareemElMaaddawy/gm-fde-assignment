"""Spec 4: area, side and topic from a matter's summary. Summaries use invented names."""

import pytest

from receptionist.data import classify as module
from receptionist.data.classify import adverse_names, classify, insurer_name
from receptionist.domain.model import SIDES, Area, Side, Topic

INSURER = "Insurer defence (instructed by Acme Mutual). "


@pytest.mark.parametrize(
    ("summary", "area", "side", "topic"),
    [
        (
            "Acting for employee. Terminated without cause after 6 yrs by Acme Foods Inc.",
            Area.EMPLOYMENT,
            Side.EMPLOYEE,
            Topic.DISMISSAL,
        ),
        (
            "Acting for employer. Defending wrongful dismissal claim by former baker (Zoe Marlowe)",
            Area.EMPLOYMENT,
            Side.EMPLOYER,
            Topic.DISMISSAL,
        ),
        (
            "Acting for tenant. T6 maintenance application against Acme Homes; no heat.",
            Area.LANDLORD_TENANT,
            Side.TENANT,
            Topic.REPAIRS,
        ),
        (
            "Acting for landlord. N4 served on Zoe Marlowe for arrears of $2,400",
            Area.LANDLORD_TENANT,
            Side.LANDLORD,
            Topic.RENT_ARREARS,
        ),
        (
            "Slip and fall on municipal sidewalk; notice served on City of Westhaven",
            Area.PERSONAL_INJURY,
            Side.PLAINTIFF,
            Topic.MUNICIPAL_FALL,
        ),
        (
            INSURER + "Dog bite claim by Zoe Marlowe against insured; contributory negligence.",
            Area.PERSONAL_INJURY,
            Side.INSURER,
            Topic.DOG_BITE,
        ),
        (
            "Dog bite; claim against Zoe Marlowe under Dog Owners' Liability Act.",
            Area.PERSONAL_INJURY,
            Side.PLAINTIFF,
            Topic.DOG_BITE,
        ),
        # A pedestrian file also mentions accident benefits, which are motor vehicle.
        (
            "Pedestrian struck at crosswalk by Zoe Marlowe. LAT application filed.",
            Area.PERSONAL_INJURY,
            Side.PLAINTIFF,
            Topic.PEDESTRIAN,
        ),
        (
            INSURER + "LAT accident benefits dispute with Zoe Marlowe; IEs arranged.",
            Area.PERSONAL_INJURY,
            Side.INSURER,
            Topic.MOTOR_VEHICLE,
        ),
        (
            INSURER + "Product liability claim by Zoe Marlowe; report commissioned.",
            Area.PERSONAL_INJURY,
            Side.INSURER,
            Topic.OTHER,
        ),
        # Words of another area inside a summary.
        (
            "Commercial lease review for tenant, landlord Acme Homes Inc.; 5-yr term.",
            Area.REAL_ESTATE,
            None,
            Topic.LEASE_REVIEW,
        ),
        (
            "Commercial lease dispute with Acme Homes Inc.; landlord's distraint challenged.",
            Area.COMMERCIAL,
            None,
            Topic.LEASE_DISPUTE,
        ),
        (
            "Separation agreement with Zoe Marlowe negotiated; parenting plan.",
            Area.FAMILY,
            None,
            Topic.SEPARATION_AGREEMENT,
        ),
        (
            "Separation from Zoe Marlowe; parenting time contested.",
            Area.FAMILY,
            None,
            Topic.PARENTING,
        ),
        (
            "Application for certificate of appointment of estate trustee with a will",
            Area.WILLS,
            None,
            Topic.PROBATE,
        ),
        (
            "Intestacy, estate of Zoe Marlowe; application for certificate without a will",
            Area.WILLS,
            None,
            Topic.INTESTACY,
        ),
    ],
)
def test_classify(summary: str, area: Area, side: Side | None, topic: Topic) -> None:
    result = classify(summary)
    assert (result.area, result.side, result.topic) == (area, side, topic)


def test_unknown_summary_has_no_area_and_no_topic() -> None:
    result = classify("Something nobody has written before.")
    assert (result.area, result.side, result.topic) == (None, None, Topic.OTHER)


def test_acting_for_the_wrong_kind_of_side_is_not_a_side() -> None:
    # Only the sides that area has count.
    assert classify("Acting for tenant. Dog bite; claim against Zoe Marlowe").side is None


COMMERCIAL_AND_INSURER = "Breach of contract claim against Acme Foods Inc. re: unpaid invoices."


def test_not_insurer_does_not_mean_plaintiff() -> None:
    assert classify(COMMERCIAL_AND_INSURER).side is None


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="mutant: not insurer, so plaintiff")
def test_mutant_not_insurer_so_plaintiff(monkeypatch: pytest.MonkeyPatch) -> None:
    def guess(summary: str, area: Area | None, stated: Side | None) -> Side:
        return Side.INSURER if summary.startswith("Insurer defence") else Side.PLAINTIFF

    monkeypatch.setattr(module, "_side", guess)
    test_not_insurer_does_not_mean_plaintiff()


@pytest.mark.parametrize("side", list(Side))
def test_every_side_belongs_to_one_area(side: Side) -> None:
    assert sum(side in sides for sides in SIDES.values()) == 1


@pytest.mark.parametrize(
    ("summary", "names"),
    [
        ("notice served on City of Westhaven within 10 days", ["City of Westhaven"]),
        ("Fall on City of Westhaven boulevard, pothole", ["City of Westhaven"]),
        ("fall at Megamart parking lot owned by Acme Homes Inc.; demand", ["Acme Homes Inc."]),
        ("structure at Acme Foods Ltd. Statement of claim issued", ["Acme Foods Ltd."]),
        ("SABS and tort claim against Zoe Marlowe. Claim issued", ["Zoe Marlowe"]),
        ("claim by former baker (Zoe Marlowe); just cause", ["Zoe Marlowe"]),
        ("Divorce application; Zoe El-Amari respondent.", ["Zoe El-Amari"]),
        ("claim against estate of Sean O'Dell; six-month limitation", ["Sean O'Dell"]),
        ("claim against ESA Foods Inc. re: invoices", ["ESA Foods Inc."]),
        ("ESA claim by Zoe Marlowe re: overtime; Response to ESA", ["Zoe Marlowe"]),
        ("complaint filed with Ministry of Labour in parallel", []),
        ("client seeks relocation to Westhaven with child, Zoe Marlowe opposing", ["Zoe Marlowe"]),
        ("rear-ended on Hwy 99; tort claim against Zoe Marlowe;", ["Zoe Marlowe"]),
        ("Mediation scheduled.", []),
        ("heat issues, city inspection orders in evidence", []),
        (INSURER + "Product liability claim by Zoe Marlowe; report", ["Zoe Marlowe"]),
    ],
)
def test_adverse_names(summary: str, names: list[str]) -> None:
    assert adverse_names(summary) == names


def test_insurer_name() -> None:
    assert insurer_name(INSURER + "Dog bite claim") == "Acme Mutual"
    assert insurer_name("Dog bite; claim against Zoe Marlowe") is None
