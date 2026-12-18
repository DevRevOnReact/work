import pytest

from jobpilot.cv_pdf import Block, section_blocks
from jobpilot.cv_periods import available, block_periods


@pytest.mark.parametrize(
    "period, expected",
    [
        ("2019-2024", False),
        ("2020 2025", None),
        ("2023-01 - 2025-09", False),
        ("01/2020 11/2025", True),
        ("Jan 2020 to Oct 2025", None),
        ("Jan. 2020 - October 20, 2025", False),
        ("2022-01-03 — 2025-10-21", True),
        ("02.04.2021 – 20.10.2025", False),
        ("20 May 2020 - 21 October 2025", True),
        ("июнь 2023 — октябрь 2025", None),
        ("март 2022 по 20 октября 2025", False),
        ("янв. 2021 - н. в.", True),
        ("2023 — настоящее время", True),
        ("jan 2024 present", True),
        ("Acme | Developer | 2022-current | Remote", True),
        ("2025-10-22 - 2025", True),
        ("", None),
        ("2024", None),
        ("2024 - 2022", None),
        ("2020 - 2023, 2024 - 2025", None),
        ("2020-02-31 - present", None),
        ("2022 - 2025-02-29", None),
    ],
)
def test_availability(period, expected):
    assert available(period, "2025-10-21") is expected


def test_future_and_invalid_releases():
    assert available("2020 - Present", "2999-01-01") is False
    assert available("2020 - 2025", "2024-02-30") is None


def test_scoped_periods():
    blocks = [
        Block("heading", "Experience"),
        *section_blocks(
            "Experience",
            [
                "Acme | Developer",
                "Jan 2023 - Present | Remote",
                "• Built services.",
                "Acme | Engineer | 2020-2021",
                "• Migrated historical records from 2010-2012.",
                "Nova | Developer",
                "• Imported 2018-2020 transactions.",
                "Shop | Developer",
                "январь 2016 — февраль 2017",
                "• Built dashboards.",
            ],
        ),
        Block("heading", "Education"),
        Block("subheading", "University | 2010-2015"),
    ]
    assert block_periods(blocks) == {
        1: "Jan 2023 - Present",
        4: "2020-2021",
        6: "",
        8: "январь 2016 — февраль 2017",
    }


def test_unnamed_experience():
    assert block_periods(
        [Block("heading", "Experience"), Block("meta", "2018 – 2020"), Block("bullet", "Built apps.")]
    ) == {-1: "2018 – 2020"}


@pytest.mark.parametrize(
    "period, canonical, expected",
    [
        ("Jan 2022 - Sep 2025 | Remote", "01/2022 09/2025", False),
        ("январь 2022 — сентябрь 2025", "01/2022 09/2025", False),
        ("2020-2025", "2020 2025", None),
        ("01/2021 – настоящее время", "01/2021 present", True),
        ("01.05.2023 — 21.10.2025", "2023-05-01 2025-10-21", True),
        ("2020-09 – 2025-10-20", "09/2020 2025-10-20", False),
        ("10/22/2023 - 10/22/2025", "2023-10-22 2025-10-22", True),
    ],
)
def test_period_from_records_matches_blocks(period, canonical, expected):
    from jobpilot.cv_knowledge import records
    from jobpilot.domain import Profile

    lines = ["Acme | Developer", period, "• Built services."]
    profile = Profile(resume_text="Jane Doe\nExperience\n" + "\n".join(lines))
    (fact,) = records(profile)
    assert fact["employer"] == lines[0]
    assert fact["period"] == canonical
    blocks = [Block("heading", "Experience"), *section_blocks("Experience", lines)]
    assert [block.kind for block in blocks] == ["heading", "subheading", "meta", "bullet"]
    assert available(fact["period"], "2025-10-21") is expected
    assert available(block_periods(blocks)[1], "2025-10-21") is expected


def test_bullet_dates_do_not_date_the_employer():
    from jobpilot.cv_knowledge import records
    from jobpilot.domain import Profile

    profile = Profile(resume_text="Jane Doe\nExperience\nAcme | Engineer\n• Imported 2020-2023 orders.")
    assert records(profile)[0]["period"] == ""
