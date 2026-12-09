"""Stable, reviewable error type shared by all modules."""


class ChartError(Exception):
    """A fail-closed error with a machine-readable code."""

    def __init__(self, code, message, details=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}

    def to_dict(self):
        data = {"code": self.code, "message": self.message}
        if self.details:
            data["details"] = self.details
        return data
