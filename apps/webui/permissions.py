from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied


def role_in(*allowed_roles):
    """
    Require a superuser, staff user, or a named Django group.
    """
    def decorator(view_func):
        @login_required
        @wraps(view_func)
        def wrapped(request, *args, **kwargs):
            if request.user.is_superuser or request.user.is_staff:
                return view_func(request, *args, **kwargs)
            user_groups = set(
                request.user.groups.values_list("name", flat=True)
            )
            if user_groups & set(allowed_roles):
                return view_func(request, *args, **kwargs)
            raise PermissionDenied
        return wrapped
    return decorator
