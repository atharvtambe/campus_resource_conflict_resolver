from .permissions import get_user_role, is_admin_or_staff, is_resource_manager


def auth_role_context(request):
    """
    Context processor adding user role information and unread notifications to all templates.
    """
    if request.user.is_authenticated:
        role = get_user_role(request.user)
        unread_count = 0
        recent_notifications = []
        try:
            from notifications.models import Notification
            unread_count = Notification.objects.filter(recipient=request.user, is_read=False).count()
            recent_notifications = list(Notification.objects.filter(recipient=request.user)[:5])
        except Exception:
            pass

        return {
            'user_role': role,
            'is_admin_or_staff': is_admin_or_staff(request.user),
            'is_resource_manager': is_resource_manager(request.user),
            'unread_notifications_count': unread_count,
            'recent_notifications': recent_notifications,
        }
    return {
        'user_role': 'Anonymous',
        'is_admin_or_staff': False,
        'is_resource_manager': False,
        'unread_notifications_count': 0,
        'recent_notifications': [],
    }
