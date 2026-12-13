"""Source metadata and eligibility for equity minute-bar research."""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from barlab.session import NXT_LAUNCH, SessionSegment

TOSS_VOLUME_START = date(2022, 11, 23)


class Venue(StrEnum):
    KRX = "KRX"
    NXT = "NXT"
    COMBINED = "COMBINED"
    SIP = "SIP"
    UNKNOWN = "UNKNOWN"


class ValueBasis(StrEnum):
    KIS_ACML_DIFF = "KIS_ACML_DIFF"
    CLOSE_X_VOLUME_SYNTHETIC = "CLOSE_X_VOLUME_SYNTHETIC"
    UNKNOWN = "UNKNOWN"


class PriceBasis(StrEnum):
    RAW = "RAW"
    ADJUSTED = "ADJUSTED"
    UNKNOWN = "UNKNOWN"


class Observation(StrEnum):
    OBSERVED = "OBSERVED"
    NO_TRADES = "NO_TRADES"
    COLLECTION_FAILURE = "COLLECTION_FAILURE"
    HALTED = "HALTED"
    PADDING = "PADDING"


class Ineligible(StrEnum):
    MIXED_VENUE = "MIXED_VENUE"
    UNKNOWN_PRICE_BASIS = "UNKNOWN_PRICE_BASIS"
    UNSUPPORTED_SESSION = "UNSUPPORTED_SESSION"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"


def toss_venue_pure(session_date: date) -> bool:
    return session_date < NXT_LAUNCH


@dataclass(frozen=True)
class BarPurity:
    venue: Venue
    session_segment: SessionSegment
    venue_pure: bool
    value_basis: ValueBasis
    price_basis: PriceBasis
    volume_valid: bool
    observation: Observation

    def exclusions(
        self,
        *,
        allowed_sessions: set[SessionSegment],
        require_venue_pure: bool,
        require_volume: bool,
    ) -> frozenset[Ineligible]:
        reasons = set()
        if require_venue_pure and (
            not self.venue_pure or self.venue in {Venue.SIP, Venue.UNKNOWN}
        ):
            reasons.add(Ineligible.MIXED_VENUE)
        if self.price_basis == PriceBasis.UNKNOWN:
            reasons.add(Ineligible.UNKNOWN_PRICE_BASIS)
        if (
            self.session_segment == SessionSegment.UNKNOWN
            or self.session_segment not in allowed_sessions
        ):
            reasons.add(Ineligible.UNSUPPORTED_SESSION)
        if self.observation is not Observation.OBSERVED or (
            require_volume and not self.volume_valid
        ):
            reasons.add(Ineligible.INSUFFICIENT_DATA)
        return frozenset(reasons)


def toss_purity(
    session_date: date,
    session_segment: SessionSegment,
    *,
    is_padding: bool,
) -> BarPurity:
    return BarPurity(
        venue=Venue.COMBINED,
        session_segment=session_segment,
        venue_pure=toss_venue_pure(session_date),
        value_basis=ValueBasis.CLOSE_X_VOLUME_SYNTHETIC,
        price_basis=PriceBasis.UNKNOWN,
        volume_valid=session_date >= TOSS_VOLUME_START,
        observation=Observation.PADDING if is_padding else Observation.OBSERVED,
    )
