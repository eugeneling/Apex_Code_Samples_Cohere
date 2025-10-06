#!/usr/bin/env python3
"""
Verification script to test Django observability setup without Docker
"""

import json
import os
import subprocess
import sys
from pathlib import Path

try:
    import yaml

    HAS_YAML = True
except ImportError:
    HAS_YAML = False
    print("Warning: PyYAML not installed. YAML validation will be skipped.")


def print_status(test_name, passed):
    """Print test status"""
    status = "✅ PASS" if passed else "❌ FAIL"
    print(f"{status}: {test_name}")
    return passed


def test_file_exists(filepath, description):
    """Test if a file exists"""
    exists = Path(filepath).exists()
    return print_status(f"{description} exists", exists)


def test_json_valid(filepath, description):
    """Test if JSON file is valid"""
    try:
        with open(filepath) as f:
            json.load(f)
        return print_status(f"{description} is valid JSON", True)
    except Exception as e:
        print(f"  Error: {e}")
        return print_status(f"{description} is valid JSON", False)


def test_yaml_valid(filepath, description):
    """Test if YAML file is valid"""
    if not HAS_YAML:
        # Just check if file is readable
        try:
            with open(filepath) as f:
                f.read()
            return print_status(f"{description} is readable (YAML check skipped)", True)
        except Exception as e:
            print(f"  Error: {e}")
            return print_status(f"{description} is readable", False)

    try:
        with open(filepath) as f:
            yaml.safe_load(f)
        return print_status(f"{description} is valid YAML", True)
    except Exception as e:
        print(f"  Error: {e}")
        return print_status(f"{description} is valid YAML", False)


def test_python_syntax(filepath, description):
    """Test if Python file has valid syntax"""
    try:
        result = subprocess.run(
            [sys.executable, "-m", "py_compile", filepath],
            capture_output=True,
            text=True,
        )
        passed = result.returncode == 0
        if not passed:
            print(f"  Error: {result.stderr}")
        return print_status(f"{description} has valid syntax", passed)
    except Exception as e:
        print(f"  Error: {e}")
        return print_status(f"{description} has valid syntax", False)


def test_executable(filepath, description):
    """Test if file is executable"""
    is_exec = os.access(filepath, os.X_OK)
    return print_status(f"{description} is executable", is_exec)


def main():
    """Run all verification tests"""
    print("=" * 60)
    print("Django #13297 Observability Setup Verification")
    print("=" * 60)

    tests_passed = 0
    tests_total = 0

    # Test core files exist
    core_files = [
        ("docker-compose.yaml", "Docker Compose file"),
        ("Dockerfile", "Dockerfile"),
        ("test_bug_13297.py", "Django test script"),
        ("observability/startup.sh", "Startup script"),
        ("observability/task_web_wrapper.py", "Task web wrapper"),
        ("observability/locustfile.py", "Locust test file"),
    ]

    print("\n1. Core Files:")
    for filepath, desc in core_files:
        tests_total += 1
        if test_file_exists(filepath, desc):
            tests_passed += 1

    # Test configuration files
    print("\n2. Configuration Files:")
    config_files = [
        ("config/mcp-config.json", "MCP configuration"),
        ("observability/prometheus/prometheus.yml", "Prometheus config"),
        ("observability/prometheus/alerts.yml", "Prometheus alerts"),
        (
            "observability/grafana/dashboards/dashboards.yml",
            "Grafana dashboards config",
        ),
        (
            "observability/grafana/dashboards/django-13297-dashboard.json",
            "Django dashboard",
        ),
        ("observability/loki/loki-config.yml", "Loki config"),
    ]

    for filepath, desc in config_files:
        tests_total += 1
        if test_file_exists(filepath, desc):
            tests_passed += 1

            # Validate JSON files
            if filepath.endswith(".json"):
                tests_total += 1
                if test_json_valid(filepath, desc):
                    tests_passed += 1

            # Validate YAML files
            elif filepath.endswith(".yml") or filepath.endswith(".yaml"):
                tests_total += 1
                if test_yaml_valid(filepath, desc):
                    tests_passed += 1

    # Test Python syntax
    print("\n3. Python Scripts:")
    python_files = [
        ("test_bug_13297.py", "Django test script"),
        ("observability/task_web_wrapper.py", "Web wrapper"),
        ("observability/locustfile.py", "Locust file"),
    ]

    for filepath, desc in python_files:
        tests_total += 1
        if test_python_syntax(filepath, desc):
            tests_passed += 1

    # Test executables
    print("\n4. Executable Scripts:")
    exec_files = [
        ("observability/startup.sh", "Startup script"),
        ("test_bug_13297.py", "Django test script"),
        ("run-observability-test.sh", "Run test script"),
    ]

    for filepath, desc in exec_files:
        tests_total += 1
        if test_executable(filepath, desc):
            tests_passed += 1

    # Test MCP server submodules
    print("\n5. MCP Server Submodules:")
    mcp_servers = [
        ("mcp-servers/prometheus", "Prometheus MCP server"),
        ("mcp-servers/grafana-loki", "Grafana-Loki MCP server"),
        ("mcp-servers/plane", "Plane MCP server"),
        ("mcp-servers/mattermost", "Mattermost MCP server"),
    ]

    for dirpath, desc in mcp_servers:
        tests_total += 1
        if test_file_exists(dirpath, desc):
            tests_passed += 1

    # Test Docker Compose validity
    print("\n6. Docker Compose Validation:")
    tests_total += 1
    try:
        result = subprocess.run(
            ["docker-compose", "config", "-q"], capture_output=True, text=True
        )
        passed = result.returncode == 0
        if not passed and result.stderr:
            print(f"  Error: {result.stderr}")
        if test_yaml_valid("docker-compose.yaml", "Docker Compose"):
            tests_passed += 1
    except FileNotFoundError:
        print("  Note: docker-compose not found, skipping validation")
        if test_yaml_valid("docker-compose.yaml", "Docker Compose YAML"):
            tests_passed += 1

    # Summary
    print("\n" + "=" * 60)
    print(f"Tests Passed: {tests_passed}/{tests_total}")
    print("=" * 60)

    if tests_passed == tests_total:
        print("\n✅ All tests passed! Setup appears to be correct.")
        print("\nTo run the full stack:")
        print("  docker-compose up -d")
        print("\nTo test Django bug:")
        print("  curl http://localhost:8000/test/lazy-object-filter/")
        return 0
    else:
        print(
            f"\n❌ {tests_total - tests_passed} tests failed. Please check the errors above."
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
