"""Custom exception hierarchy for plane-ticket."""


class PlaneTicketError(Exception):
    """Base exception for all plane-ticket errors."""


class ValidationError(PlaneTicketError, ValueError):
    """Raised when search arguments (airports, dates, passengers, etc.) are invalid."""


class ProviderError(PlaneTicketError, RuntimeError):
    """Base exception for upstream flight provider errors."""


class ProviderHTTPError(ProviderError):
    """Raised when a flight provider returns a non-200 HTTP status."""

    def __init__(self, provider: str, status_code: int, message: str | None = None) -> None:
        self.provider = provider
        self.status_code = status_code
        super().__init__(message or f"{provider} request failed with HTTP {status_code}")


class ProviderBlockedError(ProviderError):
    """Raised when a flight provider returns an anti-bot verification challenge."""

    def __init__(self, provider: str, message: str | None = None) -> None:
        self.provider = provider
        super().__init__(
            message or f"{provider} returned a temporary verification challenge or missing payload"
        )
