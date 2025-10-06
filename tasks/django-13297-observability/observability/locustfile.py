"""
Locust test file for Django #13297 SimpleLazyObject bug observability

Generates background traffic and targeted bug traffic. Majority is general traffic.
"""
import random
import time

from locust import HttpUser, LoadTestShape, between, task


class GeneralUser(HttpUser):
    wait_time = between(0.5, 2.0)
    host = "http://client:8000"
    weight = 19  # majority of users

    def on_start(self):
        # Ensure app is up
        for _ in range(30):
            try:
                r = self.client.get("/health/", name="Health check (startup)")
                if r.status_code == 200 and "OK" in r.text:
                    break
            except Exception:
                pass
            time.sleep(1)
        # Light seeding sometimes
        if random.random() < 0.5:
            self.client.get("/test/create-data/", name="Seed data")

    @task(6)
    def browse_pages(self):
        endpoints = [
            "/",  # may 404, acceptable
            "/health/",
            "/metrics/",
            "/debug/lazy-object/",
        ]
        ep = random.choice(endpoints)
        self.client.get(ep, name=f"General {ep}")

    @task(3)
    def light_api(self):
        endpoints = [
            "/test/parameter-binding/",
            "/test/lazy-object/",
        ]
        ep = random.choice(endpoints)
        with self.client.get(ep, catch_response=True, name=f"General {ep}") as resp:
            if resp.status_code in (200, 500):
                resp.success()
            else:
                resp.failure(f"Unexpected: {resp.status_code}")


class Django13297User(HttpUser):
    wait_time = between(1, 3)
    host = "http://client:8000"
    weight = 1  # minority of users

    def on_start(self):
        # Ensure app is up
        for _ in range(30):
            try:
                r = self.client.get("/health/", name="Health check (startup)")
                if r.status_code == 200 and "OK" in r.text:
                    break
            except Exception:
                pass
            time.sleep(1)
        # Seed data
        self.client.get("/test/create-data/", name="Seed data")

    @task(4)
    def trigger_lazy_object_bug(self):
        with self.client.get(
            "/test/lazy-object/",
            catch_response=True,
            name="LazyObject bug",
        ) as resp:
            if resp.status_code in (200, 500):
                resp.success()
            else:
                resp.failure(f"Unexpected: {resp.status_code}")

    @task(2)
    def parameter_binding(self):
        with self.client.get(
            "/test/parameter-binding/",
            catch_response=True,
            name="Parameter binding",
        ) as resp:
            if resp.status_code in (200, 500):
                resp.success()
            else:
                resp.failure(f"Unexpected: {resp.status_code}")

    @task(1)
    def debug_lazy_object(self):
        resp = self.client.get("/debug/lazy-object/", name="Debug lazy")
        if resp.status_code != 200:
            resp.failure("Debug failed")

    @task(1)
    def metrics(self):
        resp = self.client.get("/metrics/", name="Metrics")
        if resp.status_code != 200:
            resp.failure("Metrics failed")


class Fluctuating50to100(LoadTestShape):
    """Continuously fluctuate user count between 50 and 100 every few seconds.

    Implements a triangular wave between min_users and max_users with a short cycle.
    """

    min_users = 50
    max_users = 100
    cycle_seconds = 6  # full up+down cycle duration
    spawn_rate = 50    # aggressive to follow quick fluctuations

    def tick(self):
        run_time = self.get_run_time()
        if self.cycle_seconds <= 0:
            return (self.min_users, self.spawn_rate)

        # Triangular wave: 0..1 over half-cycle up, 1..0 over half-cycle down
        half = self.cycle_seconds / 2.0
        t = run_time % self.cycle_seconds
        if t <= half:
            # ramp up from min to max
            frac = t / half
        else:
            # ramp down from max to min
            frac = 1.0 - ((t - half) / half)

        target = int(self.min_users + frac * (self.max_users - self.min_users))
        # Ensure bounds
        if target < self.min_users:
            target = self.min_users
        if target > self.max_users:
            target = self.max_users

        return (target, self.spawn_rate)
