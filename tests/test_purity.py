from datetime import date

from barlab.purity import Ineligible, Observation, Venue, toss_purity
from barlab.session import SessionSegment

REGULAR = SessionSegment.KRX_REGULAR


def test_volume_boundary_and_venue_purity():
    older = toss_purity(date(2022, 11, 22), REGULAR, is_padding=False)
    assert older.venue_pure and not older.volume_valid
    assert older.venue is Venue.COMBINED
    boundary = toss_purity(date(2022, 11, 23), REGULAR, is_padding=False)
    assert boundary.volume_valid

    mixed = toss_purity(date(2025, 3, 4), SessionSegment.UNKNOWN, is_padding=True)
    assert not mixed.venue_pure
    assert mixed.observation is Observation.PADDING
    assert mixed.exclusions(
        allowed_sessions={REGULAR}, require_venue_pure=True, require_volume=True
    ) == frozenset(Ineligible)
    assert older.exclusions(
        allowed_sessions={REGULAR}, require_venue_pure=True, require_volume=True
    ) == {Ineligible.INSUFFICIENT_DATA, Ineligible.UNKNOWN_PRICE_BASIS}
