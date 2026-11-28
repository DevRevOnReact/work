"""Himalayas structured country and standard UTC-offset restrictions."""
from .domain import JobInput, Profile, _countries

ALL_OFFSETS = {-11, -10, -9.5, -9, -8, -7, -6, -5, -4, -3.5, -3, -2, -1, 0, 1, 2, 3, 3.5,
               4, 4.5, 5, 5.5, 5.75, 6, 6.5, 7, 8, 8.75, 9, 9.5, 10, 10.5, 11, 12, 12.75, 13, 14}
# Unknown country offsets require review. These are standard, non-DST offsets.
OFFSETS: dict[str, set[float]] = {"georgia": {4}, "armenia": {4}, "serbia": {1}, "germany": {1}, "poland": {1},
           "france": {1}, "netherlands": {1}, "spain": {0, 1}, "portugal": {-1, 0},
           "united kingdom": {0}, "india": {5.5}, "united states": {-10, -9, -8, -7, -6, -5},
           "canada": {-8, -7, -6, -5, -4, -3.5}, "australia": {8, 8.75, 9.5, 10}}


def check_geography(job: JobInput, profile: Profile) -> tuple[str, list[str]]:
    residence = _countries(profile.location)
    countries = job.remote_countries
    offsets = set(job.remote_timezone_offsets or [])
    if countries is None:
        return "unknown", ["Himalayas: country restrictions are unavailable."]
    if countries:
        allowed = set().union(*(_countries(country) for country in countries))
        if not residence:
            return "unknown", ["Himalayas: confirm your country of residence."]
        if not residence.intersection(allowed):
            return "rejected", ["Himalayas: your country is outside the explicit location restrictions."]
    if offsets and not ALL_OFFSETS.issubset(offsets):
        known: set[float] = {offset for country in residence for offset in OFFSETS.get(country, set())}
        if not known:
            return "unknown", ["Himalayas: confirm that your standard UTC offset is allowed."]
        if not known.intersection(offsets):
            return "rejected", ["Himalayas: your standard UTC offset is outside the explicit restrictions."]
    return "eligible", []
