#!/bin/bash
set -e

echo "Running observability test for issue #13297"

# Wait for services
./observability/check-observability.sh

# Run the bug reproduction script
python test_bug_13297.py
