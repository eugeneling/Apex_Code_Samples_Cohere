# APEX v2 Code Samples

First git clone the repo (and submodules)

Instructions to run:
```
uv sync

source .venv/bin/activate

apx reports run <exp_id> --tasks "django-13297-observability" --models "claude-sonnet-4-20250514" --n-trials 1 --max-workers 1
```
`<exp_id>` is the name of the folder that the run will be stored in.

Environment variables (make sure you export these before runs):
```
export OPENAI_API_KEY=<openai_key_here>
export ANTHROPIC_API_KEY=<anthropic_key_here>
```

List of tasks available:
- django-13297-observability
- integration-task-easy
- easy-localstack
- medium-localstack
- hard-localstack

Models available:
- gpt-5
- gpt-5-codex
- claude-sonnet-4-5-20250929
- claude-sonnet-4-20250514
- claude-opus-4-1-20250805