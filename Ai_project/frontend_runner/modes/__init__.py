"""F6 runner mode registry."""

from .smoke import run_smoke

try:
    from .scenario import run_scenario
    _SCENARIO = run_scenario
except ImportError:  # pragma: no cover - defensive
    _SCENARIO = None

MODES = {"smoke": run_smoke}
if _SCENARIO is not None:
    MODES["scenario"] = _SCENARIO
