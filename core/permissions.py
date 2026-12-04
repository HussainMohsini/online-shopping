"""Role-based authorization helpers.

Roles:
* Customer      - any authenticated, active, non-staff user.
* Administrator - ``is_staff`` user holding the Django model permissions
                  required by the view (the "Administrators" group carries
                  the full set; superusers hold every permission).
"""

from functools import wraps

from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied


def is_administrator(user, *perms):
    """True for an authenticated, active staff user holding all ``perms``."""
    return bool(
        user is not None
        and getattr(user, "is_authenticated", False)
        and user.is_active
        and user.is_staff
        and user.has_perms(perms)
    )


def staff_permission_required(*perms):
    """Require an active staff user with all of ``perms``.

    Anonymous users are redirected to the login page; authenticated users that
    lack the role/permissions get a 403 (never a silent redirect).
    """

    def decorator(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            user = request.user
            if not user.is_authenticated:
                return redirect_to_login(request.get_full_path())
            if not is_administrator(user, *perms):
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return wrapper

    return decorator
