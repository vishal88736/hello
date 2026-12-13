"""Deterministic tool layer (Phase 2). Importable as ``tools`` with ``code/``
on sys.path. Each function is a callable agent tool returning plain
JSON-serializable dicts; see code/SPEC.md for the verified semantics.
"""

from ._db import configure_dataset
from .ab_tests import get_ab_tests
from .allocator import greedy_allocation_suggestion
from .briefs import get_campaign_brief
from .creatives import get_ad_creatives
from .performance import get_performance_metrics
from .scopes import get_applicable_ad_limit, get_eligible_scopes_and_limits
from .validation import validate_plan

__all__ = [
    "configure_dataset",
    "get_ab_tests",
    "greedy_allocation_suggestion",
    "get_ad_creatives",
    "get_applicable_ad_limit",
    "get_campaign_brief",
    "get_eligible_scopes_and_limits",
    "get_performance_metrics",
    "validate_plan",
]
