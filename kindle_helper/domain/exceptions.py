from __future__ import annotations


class DomainError(Exception):
    """Base error for all KindleHelper domain invariant violations."""


class DomainValidationError(DomainError, ValueError):
    """Raised when input or domain state violates a validation rule."""


class EntityNotFoundError(DomainError, KeyError):
    """Raised when an aggregate root or child entity cannot be found."""


class InvalidJobStateError(DomainError, RuntimeError):
    """Raised when an operation is attempted in an incompatible job lifecycle state."""


class MailDeliveryError(DomainError, RuntimeError):
    """User-facing error raised when SMTP configuration, size guard, or delivery fails."""
