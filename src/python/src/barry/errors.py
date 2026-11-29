# MIT License - see LICENSE file in the project root for details.
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Barry contributors
"""Structured scanner failures. An incomplete scan is a result, not an error."""
from pathlib import Path

__all__ = ["RequestError", "RequestTypeError", "BackendError", "OwnerError", "BackendResponseError"]


class _Error(Exception):
    def __init__(self, message: str, *, operation: str, code: str,
                 field: str | None = None, expected: object = None) -> None:
        super().__init__(message)
        self.operation = operation
        self.code = code
        self.field = field
        self.expected = expected


class _RequestError(_Error):
    def __init__(self, message: str, *, operation: str, code: str = "invalid_field",
                 field: str | None = None, expected: object = None) -> None:
        super().__init__(message, operation=operation, code=code, field=field, expected=expected)


class RequestError(_RequestError, ValueError):
    """Invalid value or unsupported selection; fix the request and reuse the owner."""


class RequestTypeError(_RequestError, TypeError):
    """Invalid argument type; fix the request and reuse the owner."""


class BackendError(_Error, RuntimeError):
    """Installation, version, or initialization failure; repair deployment first."""

    def __init__(self, message: str, *, operation: str, code: str, field: str | None = None,
                 expected: object = None, path: Path | None = None, platform_key: str | None = None,
                 observed: object = None) -> None:
        super().__init__(message, operation=operation, code=code, field=field, expected=expected)
        self.path = path
        self.platform_key = platform_key
        self.observed = observed


class OwnerError(_Error, RuntimeError):
    """Owner is closed or invalidated; do not submit further work to it."""


class BackendResponseError(_Error, RuntimeError):
    """Unexpected native response; do not retry with a larger output buffer."""

    def __init__(self, message: str, *, operation: str, code: str = "invalid_response",
                 field: str | None = None, expected: object = None) -> None:
        super().__init__(message, operation=operation, code=code, field=field, expected=expected)
