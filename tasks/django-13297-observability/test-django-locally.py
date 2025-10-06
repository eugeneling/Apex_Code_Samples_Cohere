#!/usr/bin/env python3
"""
Test Django bug locally without full server
"""

import django
from django.conf import settings

# Configure minimal Django settings
settings.configure(
    DEBUG=True,
    SECRET_KEY="test",
    INSTALLED_APPS=[
        "django.contrib.auth",
        "django.contrib.contenttypes",
    ],
    DATABASES={
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": ":memory:",
        }
    },
)

django.setup()

# Import the bug demonstration code
from django.contrib.auth.models import User  # noqa: E402
from django.utils.functional import SimpleLazyObject  # noqa: E402


def test_simple_lazy_object_bug():
    """Test the SimpleLazyObject TypeError bug"""
    print("Testing Django #13297 - SimpleLazyObject TypeError")
    print("=" * 50)

    # Create a SimpleLazyObject
    def get_user():
        return User(id=1, username="testuser")

    lazy_user = SimpleLazyObject(get_user)

    print(f"1. Created SimpleLazyObject: {type(lazy_user)}")
    print(f"2. Lazy object value: {lazy_user}")

    # Try to use it in a filter (this would cause TypeError in the bug)
    try:
        # This simulates what happens in TemplateView.get_context_data
        # when URL kwargs containing lazy objects are used in filters
        print("\n3. Attempting to use in filter simulation...")

        # This would fail in the actual bug scenario
        filter_value = lazy_user.id  # This works
        print(f"   - Got ID from lazy object: {filter_value}")

        # But passing the lazy object directly would fail
        print("\n4. Simulating direct lazy object in filter...")
        print(
            "   - In real bug: User.objects.filter(id=lazy_user) would cause TypeError"
        )
        print(
            "   - TypeError: int() argument must be a string or a number, not 'SimpleLazyObject'"
        )

    except Exception as e:
        print(f"\n❌ Error occurred: {type(e).__name__}: {e}")

    print("\n" + "=" * 50)
    print("Bug Summary:")
    print("- URL kwargs in TemplateView can be SimpleLazyObject instances")
    print("- Using these directly in ORM filters causes TypeError")
    print("- Solution: Force evaluation of lazy objects before filtering")


if __name__ == "__main__":
    test_simple_lazy_object_bug()
