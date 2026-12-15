"""Tunecrossing core: модели, ошибки, нормализация, матчер."""

from tunecrossing.core.errors import (
    AuthExpiredError,
    GeoBlockedError,
    RateLimitedError,
    ServiceNotFoundError,
    SubscriptionRequiredError,
    TransientNetworkError,
    TunecrossingError,
    UnsupportedAction,
    UnsupportedCapabilityError,
    ValidationError,
    sanitize_diagnostics,
)
from tunecrossing.core.models import (
    LikedTracks,
    MatchCandidate,
    MatchConfidence,
    MatchResult,
    Playlist,
    PlaylistRef,
    Track,
    normalize_isrc,
)

__all__ = [
    "AuthExpiredError",
    "GeoBlockedError",
    "LikedTracks",
    "MatchCandidate",
    "MatchConfidence",
    "MatchResult",
    "Playlist",
    "PlaylistRef",
    "RateLimitedError",
    "ServiceNotFoundError",
    "SubscriptionRequiredError",
    "Track",
    "TransientNetworkError",
    "TunecrossingError",
    "UnsupportedAction",
    "UnsupportedCapabilityError",
    "ValidationError",
    "normalize_isrc",
    "sanitize_diagnostics",
]
