"""Stage 4 - automation opportunity scoring, ROI / payback business case and Power BI-ready exports.

Modules: ``config`` (validated configuration), ``catalogue`` (default opportunities, pools and
assumptions), ``evidence`` (measured warehouse inputs), ``scoring`` (normalisation, weighted
scores, ranking, weight sensitivity), ``financials`` (effort pools, benefit layers, ROI,
payback, scenarios, financial sensitivity), ``pipeline`` (orchestration, staging, SQL Gold,
checks), ``exports`` and ``cli``. Run with ``python scripts/run_prioritization.py``.
"""

from transmutiq.prioritization.config import Dimension, PrioritizationConfig, load_config

__all__ = ["Dimension", "PrioritizationConfig", "load_config"]
