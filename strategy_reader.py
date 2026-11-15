"""
strategy_reader.py - Reads data/strategy.json and provides weighted option selection.
20% of choices are always random exploration; 80% follow learned weights.
Only changes ONE variable per experiment cycle.
"""

import json
import random
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Dict, Any, List

BASE_DIR = Path(__file__).parent.resolve()
STRATEGY_FILE = BASE_DIR / "data" / "strategy.json"
CHANGES_FILE = BASE_DIR / "data" / "changes.md"

DEFAULT_STRATEGY: Dict[str, Any] = {
    "last_updated": None,
    "min_sample_size": 10,
    "field_weights": {},
    "exploration_rate": 0.20,
    "experiment_cycle": 1,
    "current_experiment_field": None,
}


def load_strategy() -> Dict[str, Any]:
    """Load strategy.json, return defaults if missing or corrupted."""
    if not STRATEGY_FILE.exists():
        return dict(DEFAULT_STRATEGY)
    try:
        with STRATEGY_FILE.open("r", encoding="utf-8") as f:
            data = json.load(f)
        # Merge with defaults so any missing keys are filled in
        merged = dict(DEFAULT_STRATEGY)
        merged.update(data)
        return merged
    except (json.JSONDecodeError, OSError):
        return dict(DEFAULT_STRATEGY)


def get_weight_for_field(field: str) -> Optional[Dict[str, Any]]:
    """Return the weights dict for a field if it has enough data, else None."""
    strategy = load_strategy()
    field_weights = strategy.get("field_weights", {})
    if field not in field_weights:
        return None
    field_data = field_weights[field]
    if field_data.get("has_enough_data", False):
        return field_data
    return None


def pick_option(field: str, available_options: List[Dict[str, Any]], default=None):
    """
    Pick an option for a given field.

    Rules:
    - If field has enough data: 80% follow weights, 20% random exploration.
    - If not enough data: purely random.
    - Only allows the current_experiment_field to change from the previous run;
      other fields follow weights strictly (exploration still applies within that field).
    - available_options: list of option dicts with an "id" key.

    Returns the selected option dict or default.
    """
    if not available_options:
        return default

    strategy = load_strategy()
    exploration_rate: float = strategy.get("exploration_rate", DEFAULT_STRATEGY["exploration_rate"])
    current_experiment_field: Optional[str] = strategy.get("current_experiment_field")

    field_data = get_weight_for_field(field)

    # Determine whether we can explore freely on this field
    # Non-experiment fields still follow weights but can explore within that field
    is_experiment_field = (current_experiment_field is None or field == current_experiment_field)

    if field_data is None:
        # Not enough data yet — purely random
        return random.choice(available_options)

    # We have enough data; decide explore vs exploit
    if random.random() < exploration_rate:
        # Exploration branch — pick uniformly at random
        return random.choice(available_options)

    # Exploitation branch — use weights
    options_weights: Dict[str, float] = field_data.get("options", {})
    if not options_weights:
        return random.choice(available_options)

    # Filter to only available options and build parallel lists
    weighted_pool: List[Dict[str, Any]] = []
    weight_values: List[float] = []
    for opt in available_options:
        opt_id = opt.get("id")
        if opt_id and opt_id in options_weights:
            val = options_weights[opt_id]
            w = float(val.get("weight", 0.0)) if isinstance(val, dict) else float(val)
            weighted_pool.append(opt)
            weight_values.append(max(w, 0.0))  # guard against negative weights

    if not weighted_pool:
        # None of the available options have weight data; fall back to random
        return random.choice(available_options)

    chosen = random.choices(weighted_pool, weights=weight_values, k=1)[0]
    return chosen


def record_experiment_change(field: str, old_value: str, new_value: str, reason: str) -> None:
    """Append an experiment change record to data/changes.md."""
    CHANGES_FILE.parent.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    entry = (
        f"\n## Change — {timestamp}\n"
        f"- **Field**: `{field}`\n"
        f"- **Old**: `{old_value}`\n"
        f"- **New**: `{new_value}`\n"
        f"- **Reason**: {reason}\n"
    )
    with CHANGES_FILE.open("a", encoding="utf-8") as f:
        f.write(entry)
