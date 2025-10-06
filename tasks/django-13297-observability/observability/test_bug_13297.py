#!/usr/bin/env python3
"""
Self-contained Django test server for Django issue #13297
Issue: SimpleLazyObject used as a parameter causes DB binding/lookup issues.

Design goals:
- No migrations or manage.py required; create schema programmatically.
- Expose /health and /metrics for observability.
- Provide endpoints that exercise the bug pattern and a data seeding endpoint.
"""

import sys

# Ensure we use Django from /testbed
sys.path.insert(0, '/testbed')

import django
from django.conf import settings

# Minimal Django settings
settings.configure(
    DEBUG=True,
    SECRET_KEY='test-secret-key',
    ALLOWED_HOSTS=['*'],
    INSTALLED_APPS=[
        'django.contrib.auth',
        'django.contrib.contenttypes',
        'django.contrib.sessions',
        'django.contrib.messages',
        'django.contrib.staticfiles',
    ],
    MIDDLEWARE=[
        'django.middleware.security.SecurityMiddleware',
        'django.contrib.sessions.middleware.SessionMiddleware',
        'django.middleware.common.CommonMiddleware',
        'django.middleware.csrf.CsrfViewMiddleware',
        'django.contrib.auth.middleware.AuthenticationMiddleware',
        'django.contrib.messages.middleware.MessageMiddleware',
    ],
    ROOT_URLCONF=__name__,
    DATABASES={
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': ':memory:',
        }
    },
    STATIC_URL='/static/',
    USE_TZ=True,
    TIME_ZONE='UTC',
)

django.setup()

from django.db import connection, models  # noqa: E402
from django.http import HttpResponse, JsonResponse  # noqa: E402
from django.shortcuts import get_object_or_404  # noqa: E402
from django.urls import path  # noqa: E402
from django.utils.functional import SimpleLazyObject  # noqa: E402


class Account(models.Model):
    name = models.CharField(max_length=100)
    slug = models.SlugField(unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        app_label = 'test'


def ensure_schema_initialized() -> None:
    """Create the Account table if it doesn't already exist (no migrations)."""
    target_table_name = Account._meta.db_table
    existing_table_names = set(connection.introspection.table_names())
    if target_table_name in existing_table_names:
        return
    # Create schema for Account model
    with connection.schema_editor() as schema_editor:
        schema_editor.create_model(Account)


def test_lazy_object_issue(request):
    """Exercise SimpleLazyObject in a lookup to surface 13297 behavior."""
    ensure_schema_initialized()

    slug_value = request.GET.get('slug', 'test-account')

    # Ensure at least one row exists
    Account.objects.get_or_create(slug=slug_value, defaults={'name': 'Test Account'})

    # Simulate the problematic code path
    lazy_slug = SimpleLazyObject(lambda: slug_value)

    error_raw = None
    error_with_str = None
    found_raw = None
    found_with_str = None

    try:
        found_raw = get_object_or_404(Account, slug=lazy_slug)
    except Exception as exc:
        error_raw = str(exc)

    try:
        found_with_str = get_object_or_404(Account, slug=str(lazy_slug))
    except Exception as exc:
        error_with_str = str(exc)

    bug_detected = (error_raw is not None) and (error_with_str is None)

    response_payload = {
        'issue': '#13297 - SimpleLazyObject parameter usage',
        'lazy_type': type(lazy_slug).__name__,
        'error_raw': error_raw,
        'error_with_str': error_with_str,
        'success_raw': found_raw is not None,
        'success_with_str': found_with_str is not None,
        'bug_detected': bug_detected,
    }

    return JsonResponse(response_payload, status=500 if bug_detected else 200)


def test_parameter_binding(request):
    """Try filtering with various types including SimpleLazyObject wrappers."""
    ensure_schema_initialized()

    # Seed a predictable slug
    Account.objects.get_or_create(slug='test-slug', defaults={'name': 'Seed Account'})

    test_values = [
        ('string', 'test-slug'),
        ('lazy_string', SimpleLazyObject(lambda: 'test-slug')),
        ('int', 123),
        ('lazy_int', SimpleLazyObject(lambda: 123)),
    ]

    results = []
    for case_name, case_value in test_values:
        try:
            exists_flag = Account.objects.filter(slug=case_value).exists()
            results.append({
                'case': case_name,
                'type': type(case_value).__name__,
                'exists': exists_flag,
                'success': True,
                'error': None,
            })
        except Exception as exc:
            results.append({
                'case': case_name,
                'type': type(case_value).__name__,
                'exists': False,
                'success': False,
                'error': str(exc),
            })

    lazy_failures = [r for r in results if 'lazy' in r['case'] and not r['success']]
    bug_detected = len(lazy_failures) > 0

    return JsonResponse({
        'test_results': results,
        'lazy_object_failures': len(lazy_failures),
        'bug_detected': bug_detected,
    }, status=500 if bug_detected else 200)


def debug_lazy_object(request):
    """Show basic behavior of SimpleLazyObject for visibility in logs/metrics."""
    lazy_value = SimpleLazyObject(lambda: 'test-value')

    payload = {
        'lazy_type': type(lazy_value).__name__,
        'str_value': str(lazy_value),
        'repr_value': repr(lazy_value),
        'is_string': isinstance(str(lazy_value), str),
    }
    return JsonResponse(payload)


def create_test_data(request):
    """Seed several rows to make queries non-trivial."""
    ensure_schema_initialized()

    Account.objects.all().delete()
    rows_to_create = [
        Account(name='Test Account 1', slug='test-account-1'),
        Account(name='Test Account 2', slug='test-account-2'),
        Account(name='Special Offer', slug='special-offer'),
        Account(name='Seed Account', slug='test-slug'),
    ]
    Account.objects.bulk_create(rows_to_create)

    return JsonResponse({'status': 'created', 'count': Account.objects.count()})


def metrics_view(request):
    """Minimal Prometheus-style metrics output."""
    # Simple static metrics; extend if you want request counters, etc.
    metrics_lines = [
        'django_13297_requests_total 1',
        'django_13297_lazy_object_errors_total 1',
    ]
    return HttpResponse('\n'.join(metrics_lines), content_type='text/plain')


urlpatterns = [
    path('test/lazy-object/', test_lazy_object_issue),
    path('test/parameter-binding/', test_parameter_binding),
    path('debug/lazy-object/', debug_lazy_object),
    path('test/create-data/', create_test_data),
    path('health/', lambda r: HttpResponse('OK')),
    path('metrics/', metrics_view),
]


def run_server() -> None:
    """Run the Django development server without migrations."""
    # Ensure schema exists and seed a couple rows so lookups can work immediately
    ensure_schema_initialized()
    Account.objects.get_or_create(slug='default', defaults={'name': 'Default Account'})
    Account.objects.get_or_create(slug='test-offer', defaults={'name': 'Test Offer'})

    from django.core.management import execute_from_command_line
    execute_from_command_line(['manage.py', 'runserver', '--noreload', '0.0.0.0:8000'])


if __name__ == '__main__':
    run_server()
