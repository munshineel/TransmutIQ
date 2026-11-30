"""Stage 3 - Discover: LLM-assisted event extraction and process mining (Groq + pm4py).

Modules:
  vocabulary     controlled activity / outcome / exception vocabulary and analytics definitions
  models         Pydantic schemas (source records, extractor output, resolved events)
  sources        read operational inputs from the Stage 2 warehouse (Silver only)
  rules          deterministic extraction (offline / mock mode)
  extraction     Groq extraction, candidate resolution, orchestration with cache
  normalization  unified event log, validation, duplicate candidates
  mining         pm4py event log, discovery, conformance, process maps
  quality        label-free quality checks and output reconciliation
  visualizations analytical charts from the Stage 3 Gold tables
  pipeline / cli orchestration (scripts/run_process_discovery.py)

Stage 3 Gold datasets are built by SQL files in sql/discovery/.
"""
