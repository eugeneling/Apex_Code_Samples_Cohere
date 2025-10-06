"""Global configuration constants for apex-code."""

# Models that don't support temperature control (require temperature = 1.0)
# Note: Use string values to avoid circular imports with harness.models
MODELS_NOT_SUPPORTING_TEMP = [
    "gpt-5",  # GPT5 model
    "gpt-5-codex",  # GPT5 Codex model
    # Add future models here that don't support temperature control
    # "future-model-name",
]

# Default temperature for models that support temperature control
DEFAULT_TEMPERATURE = 0.1

# Required temperature for models that don't support temperature control
REQUIRED_TEMPERATURE_1_0 = 1.0
