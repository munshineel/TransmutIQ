"""Stage 8 - Before/after AP processing simulation and business impact measurement.

``load_inputs`` reads measured inputs (read-only), ``run_simulation`` compares baseline manual and
TransmutIQ-assisted processing of the same invoices, ``save_simulation`` appends a run. See
docs/methodology/BUSINESS_IMPACT_SIMULATION_METHODOLOGY.md.
"""

from transmutiq.simulation.config import SimulationConfig, default_config
from transmutiq.simulation.engine import Metric, SimulationResult, run_simulation
from transmutiq.simulation.inputs import SimulationInputError, SimulationInputs, load_inputs

__all__ = ["Metric", "SimulationConfig", "SimulationInputError", "SimulationInputs", "SimulationResult",
           "default_config", "load_inputs", "run_simulation"]
