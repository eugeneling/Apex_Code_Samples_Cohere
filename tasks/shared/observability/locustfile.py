"""
Locust test file for Django #14792 Timezone conversion bug observability

This file automatically generates traffic to trigger the timezone bug so it
appears in Loki logs and Prometheus metrics. The agent should observe these
errors through the monitoring stack, not by running tests directly.
"""
import random

from locust import HttpUser, between, task


class Django14792BugTrigger(HttpUser):
    """Continuously trigger the timezone conversion bug for observability"""

    wait_time = between(1, 3)
    host = "http://client:8000"

    # Problematic timezones - Etc/GMT has reversed signs!
    # Etc/GMT+10 = UTC-10, Etc/GMT-10 = UTC+10
    PROBLEM_TIMEZONES = [
        "Etc/GMT+10",
        "Etc/GMT-10",
        "Etc/GMT+5",
        "Etc/GMT-5",
        "Etc/GMT+12",
        "Etc/GMT-12",
    ]

    NORMAL_TIMEZONES = [
        "UTC",
        "America/New_York",
        "Europe/London",
        "Asia/Tokyo",
    ]

    @task(20)
    def trigger_trunc_timezone_bug(self):
        """Test Trunc with problematic Etc/GMT timezones"""
        tz = random.choice(self.PROBLEM_TIMEZONES)
        with self.client.get(
            f"/test/trunc/timezone/?tz={tz}",
            catch_response=True,
            name="Trunc with Etc/GMT timezone",
        ) as response:
            # The bug causes incorrect SQL generation
            if "bug_detected" in response.text or "error" in response.text:
                response.success()  # Found the bug
            elif response.status_code == 200:
                response.success()  # Might be working
            else:
                response.failure(f"Unexpected response: {response.status_code}")

    @task(20)
    def trigger_extract_timezone_bug(self):
        """Test Extract with problematic Etc/GMT timezones"""
        tz = random.choice(self.PROBLEM_TIMEZONES)
        with self.client.get(
            f"/test/extract/timezone/?tz={tz}",
            catch_response=True,
            name="Extract with Etc/GMT timezone",
        ) as response:
            # The bug causes incorrect SQL generation
            if "bug_detected" in response.text or "error" in response.text:
                response.success()  # Found the bug
            elif response.status_code == 200:
                response.success()  # Might be working
            else:
                response.failure(f"Unexpected response: {response.status_code}")

    @task(10)
    def compare_timezone_results(self):
        """Compare UTC vs Etc/GMT results to highlight the bug"""
        self.client.get("/test/compare-timezones/", name="Compare timezones")

    @task(5)
    def debug_sql_generation(self):
        """Check SQL generation for problematic timezones"""
        tz = random.choice(self.PROBLEM_TIMEZONES)
        self.client.get(f"/debug/sql/timezone/?tz={tz}", name="Debug SQL for Etc/GMT")

    @task(5)
    def test_normal_timezones(self):
        """Test with normal timezones for comparison"""
        tz = random.choice(self.NORMAL_TIMEZONES)
        endpoint = random.choice(["/test/trunc/timezone/", "/test/extract/timezone/"])
        self.client.get(f"{endpoint}?tz={tz}", name="Normal timezone test")

    @task(2)
    def check_health(self):
        """Verify Django is still responding"""
        self.client.get("/health/", name="Health check")

    @task(2)
    def check_metrics(self):
        """Check Prometheus metrics endpoint"""
        self.client.get("/metrics/", name="Metrics check")

    def on_start(self):
        """Ensure test data exists"""
        self.client.get("/test/create-data/", name="Create test data")


class Django14792LoadTest(HttpUser):
    """Generate background load for more realistic observability"""

    wait_time = between(2, 5)
    host = "http://client:8000"

    @task
    def health_checks(self):
        """Regular health checks"""
        self.client.get("/health/", name="Background health")

    @task
    def metrics_checks(self):
        """Regular metrics checks"""
        self.client.get("/metrics/", name="Background metrics")
