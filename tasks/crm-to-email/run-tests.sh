#!/bin/bash

# Install pytest and dependencies
pip install pytest==8.4.1
pip install requests

# Run the pytest tests
pytest $TEST_DIR/test_outputs.py -rA
