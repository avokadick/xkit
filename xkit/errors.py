"""Public exceptions remain catchable as RuntimeError."""


class XKitError(RuntimeError):
    """Base for classified xkit failures."""


class ActionRejected(XKitError):
    """The API rejected a request."""


class AccountSuspended(XKitError):
    """X explicitly reported suspension."""


class AuthenticationError(XKitError):
    """Authentication failed or the session was rejected."""


class OAuthError(XKitError):
    """OAuth authorization failed."""


class RateLimited(XKitError):
    """Retry delay in seconds, when supplied by X."""

    def __init__(self, message: str, retry_after: int | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class InvalidResponse(XKitError):
    """The response did not establish the requested result."""
