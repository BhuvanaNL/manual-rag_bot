from rest_framework import permissions
from django.shortcuts import redirect
from functools import wraps

class IsAdmin(permissions.BasePermission):
    """Allows access only to authenticated users with ADMIN role."""
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.role == 'ADMIN')

class IsEngineer(permissions.BasePermission):
    """Allows access only to authenticated users with ENGINEER role."""
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.role == 'ENGINEER')

class IsSupervisor(permissions.BasePermission):
    """Allows access to authenticated users with SUPERVISOR or ADMIN role."""
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and request.user.role in ['SUPERVISOR', 'ADMIN'])

def role_required(allowed_roles):
    """
    Decorator for template views to redirect users to their role-appropriate page
    if they do not have the required role.
    """
    if isinstance(allowed_roles, str):
        allowed_roles = [allowed_roles]

    def decorator(view_func):
        @wraps(view_func)
        def _wrapped_view(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect('accounts:login')
            if request.user.role not in allowed_roles:
                if request.user.role == 'ADMIN':
                    return redirect('accounts:admin_panel')
                elif request.user.role == 'SUPERVISOR':
                    return redirect('assistant:supervisor')
                else:
                    return redirect('assistant:assistant')
            return view_func(request, *args, **kwargs)
        return _wrapped_view
    return decorator

