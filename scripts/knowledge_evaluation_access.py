"""Keep frozen held-out evaluation disabled until a separately reviewed executor exists."""

from __future__ import annotations

class SealedAccessError(ValueError):
    """Stable, content-free partition access denial."""

    def __init__(self, code: str = "sealed_evaluation_disabled") -> None:
        self.code = code
        super().__init__(code)


def require_sealed_access() -> None:
    """Deny every held-out execution path until an independently reviewed gate exists.

    Environment variables and CLI flags are caller-controlled metadata, not
    proof of human approval. A future executor must establish approval at a
    trusted platform boundary before this contract can change.
    """
    raise SealedAccessError()
