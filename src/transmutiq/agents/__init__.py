"""Stage 6 - Intelligent AP exception agent (deterministic financial controls, optional LLM narrative).

Entry points: :class:`transmutiq.agents.exception_agent.ExceptionAgent` (one invoice),
:func:`transmutiq.agents.pipeline.run_agent` (batch, DuckDB audit trail, exports) and the CLI
``python scripts/run_exception_agent.py``. All decisions are simulated: nothing is paid and no e-mail is sent.
See docs/architecture/STAGE_6_EXCEPTION_AGENT.md.
"""

from transmutiq.agents.config import AGENT_VERSION

__all__ = ["AGENT_VERSION"]
