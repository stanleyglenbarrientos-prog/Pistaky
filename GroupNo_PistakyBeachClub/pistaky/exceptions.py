"""Custom exceptions for the Pistaky Beach Club system.

Every error the program raises on purpose inherits from ``ClubError``, so the
web layer can catch one base class and show a friendly message instead of
crashing.
"""


class ClubError(Exception):
    """Base class for every expected error in the system."""


class ValidationError(ClubError):
    """A value failed validation (empty name, negative price, bad date...)."""


class DuplicateIDError(ClubError):
    """A record with the same ID already exists."""


class RecordNotFoundError(ClubError):
    """No record exists for the requested ID."""


class OutOfStockError(ClubError):
    """Not enough stock to fulfil an order line."""


class PaymentError(ClubError):
    """An online payment was declined or the payment details are invalid."""


class AuthenticationError(ClubError):
    """Wrong staff ID or PIN."""


class PermissionDeniedError(ClubError):
    """The signed-in staff member is not allowed to do this action."""


class DataFileError(ClubError):
    """A data file could not be read or written."""
