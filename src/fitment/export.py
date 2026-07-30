"""Cache-backed export operations.

The implementation lives in :mod:`fitment.workflow`; this module remains the
stable extension point for Phase 3 cumulative snapshot export.
"""

from fitment.workflow import export_batch, verify_export

__all__ = ["export_batch", "verify_export"]
