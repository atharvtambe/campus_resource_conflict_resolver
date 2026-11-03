"""
Custom DRF Permissions for Campus Resource Conflict Resolver API.
Enforces object-level and role-based permissions (Students, Faculty, Resource Managers, Admins).
"""

from rest_framework import permissions
from campus_resolver.permissions import (
    is_admin_or_staff,
    is_resource_manager,
    can_manage_booking,
    can_cancel_booking,
    can_view_booking,
)


class IsAdminOrResourceManager(permissions.BasePermission):
    """
    Allows access only to authenticated system administrators or designated resource managers.
    """
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and is_resource_manager(request.user))


class IsOwnerOrManager(permissions.BasePermission):
    """
    Object-level permission allowing:
      - The user who created the booking to view/cancel it.
      - Staff and Resource Managers to view/manage all bookings.
    """
    def has_object_permission(self, request, view, obj):
        if not request.user or not request.user.is_authenticated:
            return False

        if is_resource_manager(request.user):
            return True

        # Owner check
        return obj.user_id == request.user.id


class CanCancelBookingPermission(permissions.BasePermission):
    """
    Checks if user is allowed to cancel the specified booking:
      - Resource managers can cancel any booking.
      - Regular users can cancel only their own PENDING or APPROVED bookings.
    """
    def has_object_permission(self, request, view, obj):
        return can_cancel_booking(request.user, obj)


class CanManageBookingPermission(permissions.BasePermission):
    """
    Permission to approve or reject a booking request:
      - Requires Resource Manager or Administrator role.
    """
    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and is_resource_manager(request.user))

    def has_object_permission(self, request, view, obj):
        return can_manage_booking(request.user, obj)
