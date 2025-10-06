#!/usr/bin/env python3
"""
Test script for Django issue #13297
Issue: SimpleLazyObject in get_context_data kwargs causing database errors
"""

import sys

# Ensure we use Django from /testbed
sys.path.insert(0, "/testbed")


import django
from django.conf import settings

# Configure Django settings
settings.configure(
    DEBUG=True,
    SECRET_KEY="test-secret-key",
    INSTALLED_APPS=[
        "django.contrib.auth",
        "django.contrib.contenttypes",
        "django.contrib.sessions",
        "django.contrib.messages",
        "django.contrib.staticfiles",
    ],
    MIDDLEWARE=[
        "django.middleware.security.SecurityMiddleware",
        "django.contrib.sessions.middleware.SessionMiddleware",
        "django.middleware.common.CommonMiddleware",
        "django.middleware.csrf.CsrfViewMiddleware",
        "django.contrib.auth.middleware.AuthenticationMiddleware",
        "django.contrib.messages.middleware.MessageMiddleware",
    ],
    ROOT_URLCONF=__name__,
    DATABASES={
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": ":memory:",
        }
    },
    STATIC_URL="/static/",
    USE_TZ=True,
    TIME_ZONE="UTC",
)

django.setup()

# Now import Django components after setup
from django.db import connection, models  # noqa: E402
from django.http import HttpResponse, JsonResponse  # noqa: E402
from django.shortcuts import get_object_or_404  # noqa: E402
from django.urls import path  # noqa: E402
from django.utils.functional import SimpleLazyObject  # noqa: E402
from django.views.generic import TemplateView  # noqa: E402


# Create test model
class Account(models.Model):
    name = models.CharField(max_length=100)
    slug = models.SlugField(unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = "test"


def test_lazy_object_issue(request):
    """Test SimpleLazyObject parameter binding issue"""
    slug = request.GET.get("slug", "test-account")

    # Clear queries log
    connection.queries_log.clear()

    # Create test account if doesn't exist
    try:
        Account.objects.get(slug=slug)
    except Account.DoesNotExist:
        Account.objects.create(name="Test Account", slug=slug)

    # Test problematic code pattern
    class TestView(TemplateView):
        template_name = "test.html"

        def get_context_data(self, **kwargs):
            # This mimics the problematic pattern from issue #13297
            offer_slug = kwargs.get("offer_slug", "")

            # Check if offer_slug is a SimpleLazyObject
            is_lazy = isinstance(offer_slug, SimpleLazyObject)

            try:
                # This should fail with SimpleLazyObject in Django 3.1+
                offer = get_object_or_404(Account, slug=offer_slug)
                error = None
            except Exception as e:
                error = str(e)
                offer = None

            # Try with explicit string conversion
            try:
                offer_str = get_object_or_404(Account, slug=str(offer_slug))
                error_str = None
            except Exception as e:
                error_str = str(e)
                offer_str = None

            return {
                "is_lazy": is_lazy,
                "offer_slug_type": type(offer_slug).__name__,
                "raw_value": repr(offer_slug),
                "error": error,
                "error_with_str": error_str,
                "success": offer is not None,
                "success_with_str": offer_str is not None,
            }

    # Simulate the issue by creating a lazy object
    lazy_slug = SimpleLazyObject(lambda: slug)

    view = TestView()
    view.request = request
    context = view.get_context_data(offer_slug=lazy_slug)

    # Get executed queries
    queries = [q["sql"] for q in connection.queries]

    response_data = {
        "issue": "#13297 - SimpleLazyObject in get_context_data",
        "context": context,
        "queries_executed": len(queries),
        "queries": queries[:5],  # First 5 queries
        "bug_detected": context["is_lazy"]
        and context["error"]
        and not context["error_with_str"],
    }

    # Return 500 if bug detected
    status = 500 if response_data["bug_detected"] else 200

    return JsonResponse(response_data, status=status)


def test_parameter_binding(request):
    """Test database parameter binding with different types"""

    # Test different parameter types
    test_cases = [
        ("string", "test-slug"),
        ("lazy_string", SimpleLazyObject(lambda: "test-slug")),
        ("int", 123),
        ("lazy_int", SimpleLazyObject(lambda: 123)),
    ]

    results = []

    for case_name, value in test_cases:
        try:
            # Try to query with the value
            connection.queries_log.clear()
            list(Account.objects.filter(slug=value))

            result = {
                "case": case_name,
                "type": type(value).__name__,
                "success": True,
                "error": None,
                "query_count": len(connection.queries),
            }
        except Exception as e:
            result = {
                "case": case_name,
                "type": type(value).__name__,
                "success": False,
                "error": str(e),
                "query_count": 0,
            }

        results.append(result)

    # Check if lazy objects cause issues
    lazy_failures = [r for r in results if "lazy" in r["case"] and not r["success"]]

    return JsonResponse(
        {
            "test_results": results,
            "lazy_object_failures": len(lazy_failures),
            "bug_detected": len(lazy_failures) > 0,
        },
        status=500 if lazy_failures else 200,
    )


def debug_lazy_object(request):
    """Debug SimpleLazyObject behavior"""

    # Create various lazy objects
    lazy_str = SimpleLazyObject(lambda: "test-value")
    lazy_int = SimpleLazyObject(lambda: 42)
    lazy_none = SimpleLazyObject(lambda: None)

    # Test string conversion
    results = {
        "lazy_str": {
            "type": type(lazy_str).__name__,
            "str_value": str(lazy_str),
            "repr_value": repr(lazy_str),
            "is_string": isinstance(str(lazy_str), str),
        },
        "lazy_int": {
            "type": type(lazy_int).__name__,
            "str_value": str(lazy_int),
            "int_value": int(lazy_int),
            "is_int": isinstance(int(lazy_int), int),
        },
        "database_test": {},
    }

    # Test with actual database operations
    try:
        # This might fail
        Account.objects.filter(slug=lazy_str).exists()
        results["database_test"]["filter_lazy"] = "success"
    except Exception as e:
        results["database_test"]["filter_lazy"] = f"error: {e}"

    try:
        # This should work
        Account.objects.filter(slug=str(lazy_str)).exists()
        results["database_test"]["filter_str"] = "success"
    except Exception as e:
        results["database_test"]["filter_str"] = f"error: {e}"

    return JsonResponse(results)


def create_test_data(request):
    """Create test accounts"""
    Account.objects.all().delete()

    accounts = [
        Account(name="Test Account 1", slug="test-account-1"),
        Account(name="Test Account 2", slug="test-account-2"),
        Account(name="Special Offer", slug="special-offer"),
    ]

    Account.objects.bulk_create(accounts)

    return JsonResponse(
        {"status": "Test data created", "count": Account.objects.count()}
    )


# Simple metrics view
def metrics_view(request):
    """Prometheus-style metrics"""
    metrics = [
        "django_13297_requests_total 1",
        "django_13297_lazy_object_errors_total 1",
    ]

    return HttpResponse("\n".join(metrics), content_type="text/plain")


# URL patterns
urlpatterns = [
    # Test endpoints
    path("test/lazy-object/", test_lazy_object_issue),
    path("test/parameter-binding/", test_parameter_binding),
    path("debug/lazy-object/", debug_lazy_object),
    path("test/create-data/", create_test_data),
    # Monitoring endpoints
    path("health/", lambda r: HttpResponse("OK")),
    path("metrics/", metrics_view),
]


def run_server():
    """Run the Django test server"""
    from django.core.management import execute_from_command_line

    # Run migrations
    execute_from_command_line(["manage.py", "migrate"])

    # Create initial test data
    print("\nCreating test data...")
    try:
        Account.objects.create(name="Default Account", slug="default")
        Account.objects.create(name="Test Offer", slug="test-offer")
    except:
        pass  # Data might already exist

    print("\n" + "=" * 70)
    print("Django #13297 SimpleLazyObject Bug Test Server")
    print("=" * 70)
    print("\nThe Bug: SimpleLazyObject in get_context_data causes database errors")
    print("when used as query parameters without explicit string conversion.")
    print("\nTest URLs:")
    print("  http://localhost:8000/test/lazy-object/")
    print("  http://localhost:8000/test/parameter-binding/")
    print("  http://localhost:8000/debug/lazy-object/")
    print("=" * 70 + "\n")

    # Run development server
    execute_from_command_line(["manage.py", "runserver", "--noreload", "0.0.0.0:8000"])


if __name__ == "__main__":
    run_server()
