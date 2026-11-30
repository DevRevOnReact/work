import pytest
from fastapi.testclient import TestClient

from jobpilot.api import app
from jobpilot.db import session
from jobpilot.models import now
from jobpilot.top_vacancies import save_top_vacancies
from jobpilot.vacancy_regions import listing_regions
from test_notifications import job, search


@pytest.mark.parametrize("location,expected", [
    ("Remote EMEA", ["EMEA"]), ("Remote Europe", ["EUROPE"]), ("European Union", ["EUROPE"]),
    ("Berlin, Germany", ["EUROPE"]), ("Georgia", ["EMEA"]), ("Remote USA", ["USA"]),
    ("Remote — United States", ["USA"]), ("Toronto, Canada", ["CANADA"]), ("Singapore", ["ASIA"]),
    ("India", ["ASIA"]), ("APAC", ["ASIA"]), ("Worldwide", ["OTHER"]), ("Remote", ["OTHER"]),
    ("Remote USA / Canada", ["USA", "CANADA"]), ("Europe and Asia", ["EUROPE", "ASIA"]),
    ("California, US", ["USA"]), ("Remote — CA", ["OTHER"]),
    ("New York City", ["USA"]), ("Berlin", ["EUROPE"]), ("Toronto", ["CANADA"]),
    ("London, Ontario", ["CANADA"]), ("London, Canada", ["CANADA"]), ("Tokyo", ["ASIA"]),
    ("Nigeria", ["EMEA"]), ("Work with us", ["OTHER"]),
    ("Paris, Texas", ["USA"]), ("London, Brazil", ["OTHER"]),
    ("Dubai", ["EMEA"]), ("Batumi", ["EMEA"]),
])
def test_regions_use_listing_location_and_keep_uncertainty(location, expected):
    assert listing_regions({"location": location}) == expected


def test_structured_countries_override_marketing_location_and_descriptions_are_ignored():
    assert listing_regions({"location": "Worldwide", "remote_countries": ["US", "CA"]}) == ["USA", "CANADA"]
    assert listing_regions({"location": "US", "remote_countries": []}) == ["OTHER"]
    assert listing_regions({"location": "Remote", "description": "Our offices are in New York and Canada"}) == ["OTHER"]
    assert listing_regions({"location": "Worldwide", "remote_countries": ["DE", "IN"]}) == ["EUROPE", "ASIA"]


def test_filter_counts_apply_before_pagination_and_favorites_keep_regions(db):
    saved = search(db)
    values = [dict(job(f"https://example.org/{i}"), title=f"Frontend Engineer {i}", external_id=str(i), location=place,
                   published_at=now().isoformat()) for i, place in enumerate(["Remote EMEA", "Remote Europe", "USA / Canada", "India", "Worldwide"])]
    save_top_vacancies(db, saved, values); db.commit()
    app.dependency_overrides[session] = lambda: db
    try:
        client = TestClient(app)
        data = client.get("/top-vacancies?region=USA&limit=1").json()
        assert data["all_count"] == 5 and data["total"] == 1 and len(data["items"]) == 1
        assert data["region_counts"] == {"EMEA": 1, "EUROPE": 1, "USA": 1, "CANADA": 1, "ASIA": 1, "OTHER": 1}
        assert data["items"][0]["regions"] == ["USA", "CANADA"]
        assert client.get("/top-vacancies?region=invalid").status_code == 422
        assert client.get("/top-vacancies?region=USA&offset=1").json()["items"] == []
        client.put(f"/top-vacancies/{data['items'][0]['id']}/favorite", json={"favorite": True})
        assert client.get("/top-vacancies?favorites=true&region=CANADA").json()["total"] == 1
        assert client.get("/top-vacancies?favorites=true&region=EUROPE").json()["total"] == 0
    finally:
        app.dependency_overrides.clear()
