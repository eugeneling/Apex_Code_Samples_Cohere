#!/bin/bash

pip install pytest==8.4.1
pip install requests

pytest $TEST_DIR/test_s3_bucket.py -rA
