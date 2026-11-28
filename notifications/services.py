import logging
from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction
from django.contrib.auth.models import User
from .models import Notification, NotificationPreference

logger = logging.getLogger(__name__)


def create_notification(recipient, notification_type, title, message, booking=None, force_in_app=False):
    """
    Creates a durable Notification record in MySQL and pushes a real-time event
    to the recipient's Channels group. Respects user preferences.
    """
    if not recipient or not recipient.is_authenticated:
        return None

    prefs = NotificationPreference.get_for_user(recipient)

    # Check notification-specific preference toggles
    if notification_type == Notification.NotificationType.MAINTENANCE_SCHEDULED and not prefs.maintenance_enabled:
        logger.info(f"Notification suppressed by maintenance preference for user {recipient.username}")
        return None

    if not prefs.in_app_enabled and not force_in_app:
        logger.info(f"In-app notification suppressed by user preference for user {recipient.username}")
        return None

    notification = Notification.objects.create(
        recipient=recipient,
        booking=booking,
        notification_type=notification_type,
        title=title,
        message=message
    )

    # Push to WebSocket via Channels
    channel_layer = get_channel_layer()
    if channel_layer:
        def send_channel_message():
            try:
                unread_count = Notification.objects.filter(recipient=recipient, is_read=False).count()
                payload = {
                    'id': notification.id,
                    'notification_type': notification.notification_type,
                    'title': notification.title,
                    'message': notification.message,
                    'booking_id': booking.id if booking else None,
                    'created_at': notification.created_at.isoformat(),
                    'is_read': False,
                    'unread_count': unread_count,
                }
                async_to_sync(channel_layer.group_send)(
                    f"user_{recipient.id}",
                    {
                        'type': 'notification_message',
                        'data': payload,
                    }
                )
            except Exception as e:
                logger.warning(f"Failed to dispatch channel notification: {e}")

        # Dispatch after the database transaction commits safely
        transaction.on_commit(send_channel_message)

    return notification


def notify_booking_created(booking):
    """Notify requester and resource managers/staff of a new booking request."""
    # Notify requester
    create_notification(
        recipient=booking.user,
        notification_type=Notification.NotificationType.BOOKING_REQUESTED,
        title="Booking Request Submitted",
        message=f"Your request for '{booking.resource.name}' on {booking.start_time.strftime('%b %d, %Y %H:%M')} has been submitted and is pending review.",
        booking=booking
    )

    # Notify managers and staff
    managers = User.objects.filter(is_staff=True).exclude(id=booking.user.id)
    for manager in managers:
        create_notification(
            recipient=manager,
            notification_type=Notification.NotificationType.BOOKING_REQUESTED,
            title="New Booking Request Needs Review",
            message=f"User {booking.user.username} submitted a booking request for '{booking.resource.name}' ({booking.start_time.strftime('%b %d, %H:%M')} - {booking.end_time.strftime('%H:%M')}).",
            booking=booking
        )


def notify_booking_approved(booking):
    """Notify requester that their booking was approved."""
    create_notification(
        recipient=booking.user,
        notification_type=Notification.NotificationType.BOOKING_APPROVED,
        title="Booking Approved",
        message=f"Good news! Your booking for '{booking.resource.name}' from {booking.start_time.strftime('%b %d, %Y %H:%M')} to {booking.end_time.strftime('%H:%M')} has been approved.",
        booking=booking
    )


def notify_booking_rejected(booking, reason=""):
    """Notify requester that their booking was rejected."""
    msg = f"Your booking request for '{booking.resource.name}' on {booking.start_time.strftime('%b %d, %Y %H:%M')} was rejected."
    if reason:
        msg += f" Reason: {reason}"
    create_notification(
        recipient=booking.user,
        notification_type=Notification.NotificationType.BOOKING_REJECTED,
        title="Booking Request Rejected",
        message=msg,
        booking=booking
    )


def notify_booking_cancelled(booking, cancelled_by=None):
    """Notify requester or manager that a booking was cancelled."""
    if cancelled_by and cancelled_by != booking.user:
        # Cancelled by manager
        create_notification(
            recipient=booking.user,
            notification_type=Notification.NotificationType.BOOKING_CANCELLED,
            title="Booking Cancelled by Administrator",
            message=f"Your booking for '{booking.resource.name}' on {booking.start_time.strftime('%b %d, %Y %H:%M')} was cancelled by an administrator.",
            booking=booking
        )
    else:
        # Cancelled by user - notify managers
        managers = User.objects.filter(is_staff=True).exclude(id=booking.user.id)
        for manager in managers:
            create_notification(
                recipient=manager,
                notification_type=Notification.NotificationType.BOOKING_CANCELLED,
                title="Booking Cancelled",
                message=f"User {booking.user.username} has cancelled their booking for '{booking.resource.name}' on {booking.start_time.strftime('%b %d, %Y %H:%M')}.",
                booking=booking
            )


def notify_maintenance_scheduled(maintenance_block, affected_bookings=None):
    """Notify affected booking owners of a maintenance schedule block."""
    if not affected_bookings:
        from bookings.models import Booking
        affected_bookings = Booking.objects.filter(
            resource=maintenance_block.resource,
            status__in=['CONFIRMED', 'PENDING'],
            start_time__lt=maintenance_block.end_time,
            end_time__gt=maintenance_block.start_time
        ).select_related('user', 'resource')

    notified_users = set()
    for booking in affected_bookings:
        if booking.user not in notified_users:
            notified_users.add(booking.user)
            create_notification(
                recipient=booking.user,
                notification_type=Notification.NotificationType.MAINTENANCE_SCHEDULED,
                title="Maintenance Conflict Alert",
                message=f"Maintenance has been scheduled on '{maintenance_block.resource.name}' from {maintenance_block.start_time.strftime('%b %d, %H:%M')} to {maintenance_block.end_time.strftime('%b %d, %H:%M')}. Your booking may be affected: {maintenance_block.reason or 'Scheduled Maintenance'}.",
                booking=booking
            )
