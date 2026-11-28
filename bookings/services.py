from django.db import transaction
from django.utils import timezone
from django.conf import settings
from django.core.mail import send_mail
import logging
from .models import Booking, BookingStatus, BookingHistory
from resources.models import Resource, ResourceBlock

logger = logging.getLogger(__name__)


class BookingError(Exception):
    """Base exception for booking workflow failures."""
    pass


class BookingConflictError(BookingError):
    """Raised when a requested reservation overlaps with an existing reservation or maintenance window."""
    pass


class InactiveResourceError(BookingError):
    """Raised when attempting to book a deactivated resource."""
    pass


class InvalidTimeRangeError(BookingError):
    """Raised when start_time >= end_time or duration is invalid."""
    pass


def get_conflicting_bookings(resource, start_time, end_time, exclude_booking_id=None):
    """
    Finds existing bookings that conflict with the requested half-open interval [start_time, end_time).
    A conflict exists when:
      existing.start_time < requested_end AND existing.end_time > requested_start
    Both PENDING and APPROVED bookings are considered blocking according to project policy.
    """
    conflicts = Booking.objects.filter(
        resource=resource,
        start_time__lt=end_time,
        end_time__gt=start_time,
        status__in=[BookingStatus.PENDING, BookingStatus.APPROVED]
    )
    if exclude_booking_id:
        conflicts = conflicts.exclude(id=exclude_booking_id)
    return conflicts


def get_conflicting_maintenance_blocks(resource, start_time, end_time):
    """
    Finds maintenance blocks that overlap with the requested interval.
    """
    return ResourceBlock.objects.filter(
        resource=resource,
        start_time__lt=end_time,
        end_time__gt=start_time
    )


def has_booking_conflict(resource, start_time, end_time, exclude_booking_id=None):
    """
    Returns True if either a blocking reservation or maintenance window overlaps with the requested slot.
    """
    booking_conflicts = get_conflicting_bookings(resource, start_time, end_time, exclude_booking_id)
    if booking_conflicts.exists():
        return True
    
    maintenance_conflicts = get_conflicting_maintenance_blocks(resource, start_time, end_time)
    if maintenance_conflicts.exists():
        return True

    return False


@transaction.atomic
def record_booking_history(booking, changed_by, old_status, new_status, remarks=""):
    """
    Audit logger helper to create a history record when a booking status changes.
    """
    return BookingHistory.objects.create(
        booking=booking,
        changed_by=changed_by,
        old_status=old_status,
        new_status=new_status,
        remarks=remarks
    )


@transaction.atomic
def create_booking_atomic(user, resource, start_time, end_time, purpose, remarks="Booking request submitted."):
    """
    Concurrency-safe booking creation using row-level locking (select_for_update).
    Locks the resource row during the transaction to serialize simultaneous requests for the same resource,
    preventing race conditions / duplicate bookings on MySQL.
    """
    if start_time >= end_time:
        raise InvalidTimeRangeError("Booking start time must be strictly earlier than end time.")

    # Acquire pessimistic row-level lock on the resource
    locked_resource = Resource.objects.select_for_update().get(id=resource.id)

    if not locked_resource.is_active:
        raise InactiveResourceError(f"Resource '{locked_resource.name}' is currently inactive.")

    # Verify no conflicting booking exists in the locked transaction
    if has_booking_conflict(locked_resource, start_time, end_time):
        raise BookingConflictError(
            f"Schedule Conflict: Resource '{locked_resource.name}' is unavailable during this time interval."
        )

    booking = Booking.objects.create(
        user=user,
        resource=locked_resource,
        start_time=start_time,
        end_time=end_time,
        purpose=purpose,
        status=BookingStatus.PENDING
    )

    record_booking_history(
        booking=booking,
        changed_by=user,
        old_status="",
        new_status=BookingStatus.PENDING,
        remarks=remarks
    )

    def dispatch_created_notification():
        try:
            from notifications.services import notify_booking_created
            notify_booking_created(booking)
        except Exception as notif_err:
            logger.warning(f"Failed to dispatch booking created notification: {notif_err}")

    transaction.on_commit(dispatch_created_notification)

    return booking


@transaction.atomic
def approve_booking_atomic(booking_id, approved_by, remarks="Approved by administrator."):
    """
    Concurrency-safe booking approval workflow.
    Locks both the booking and its resource to guarantee no conflicting approved booking
    was committed simultaneously.
    """
    booking = Booking.objects.select_for_update().select_related('resource').get(id=booking_id)
    Resource.objects.select_for_update().get(id=booking.resource_id)

    if booking.status == BookingStatus.APPROVED:
        return booking

    if booking.status in [BookingStatus.CANCELLED, BookingStatus.REJECTED]:
        raise BookingError(f"Cannot approve a {booking.get_status_display().lower()} booking.")

    # Check if another booking has already been APPROVED for an overlapping slot
    approved_conflicts = Booking.objects.filter(
        resource=booking.resource,
        start_time__lt=booking.end_time,
        end_time__gt=booking.start_time,
        status=BookingStatus.APPROVED
    ).exclude(id=booking.id)

    if approved_conflicts.exists():
        raise BookingConflictError("Another reservation has already been approved for this overlapping time slot.")

    # Check maintenance blocks
    maintenance_conflicts = get_conflicting_maintenance_blocks(booking.resource, booking.start_time, booking.end_time)
    if maintenance_conflicts.exists():
        raise BookingConflictError("Resource is scheduled for maintenance during this time slot.")

    old_status = booking.status
    booking.status = BookingStatus.APPROVED
    booking.save()

    record_booking_history(
        booking=booking,
        changed_by=approved_by,
        old_status=old_status,
        new_status=BookingStatus.APPROVED,
        remarks=remarks
    )

    def dispatch_approved_notification():
        try:
            from notifications.services import notify_booking_approved
            notify_booking_approved(booking)
        except Exception as notif_err:
            logger.warning(f"Failed to dispatch booking approved notification: {notif_err}")

    transaction.on_commit(dispatch_approved_notification)

    return booking


@transaction.atomic
def reject_booking_atomic(booking_id, rejected_by, reason="Rejected by administrator."):
    """
    Rejects a pending booking and records the reason in audit history.
    Freed slots automatically become available to other users.
    """
    booking = Booking.objects.select_for_update().get(id=booking_id)

    if booking.status == BookingStatus.REJECTED:
        return booking

    old_status = booking.status
    booking.status = BookingStatus.REJECTED
    booking.save()

    record_booking_history(
        booking=booking,
        changed_by=rejected_by,
        old_status=old_status,
        new_status=BookingStatus.REJECTED,
        remarks=reason
    )

    def dispatch_rejected_notification():
        try:
            from notifications.services import notify_booking_rejected
            notify_booking_rejected(booking, reason=reason)
        except Exception as notif_err:
            logger.warning(f"Failed to dispatch booking rejected notification: {notif_err}")

    transaction.on_commit(dispatch_rejected_notification)

    return booking


@transaction.atomic
def cancel_booking_atomic(booking_id, cancelled_by, reason=""):
    """
    Cancels an eligible pending or approved booking and records the cancellation in audit history.
    """
    booking = Booking.objects.select_for_update().get(id=booking_id)

    if booking.status in [BookingStatus.CANCELLED, BookingStatus.REJECTED]:
        return booking

    old_status = booking.status
    booking.status = BookingStatus.CANCELLED
    booking.save()

    remarks = f"Cancelled by {cancelled_by.username}."
    if reason:
        remarks += f" Reason: {reason}"

    record_booking_history(
        booking=booking,
        changed_by=cancelled_by,
        old_status=old_status,
        new_status=BookingStatus.CANCELLED,
        remarks=remarks
    )

    def dispatch_cancelled_notification():
        try:
            from notifications.services import notify_booking_cancelled
            notify_booking_cancelled(booking, cancelled_by=cancelled_by)
        except Exception as notif_err:
            logger.warning(f"Failed to dispatch booking cancelled notification: {notif_err}")

    transaction.on_commit(dispatch_cancelled_notification)

    return booking


def send_booking_email(booking, event, rejection_reason=""):
    """
    Sends email notifications for booking workflow events:
      - "requested": Request received and is pending approval.
      - "approved":  Booking confirmed with slot details.
      - "rejected":  Request not approved, including rejection reason if provided.

    Follows the PDF specification:
      - Reads recipient email from booking.user.email.
      - Uses django.core.mail.send_mail with settings.DEFAULT_FROM_EMAIL.
      - Never fails silently during delivery attempts unless desired by caller.
    """
    recipient = getattr(booking.user, 'email', None)
    if not recipient:
        logger.warning(f"No email address found for user '{booking.user.username}' on booking #{booking.id}.")
        return False

    resource_name = booking.resource.name
    start = timezone.localtime(booking.start_time)
    end = timezone.localtime(booking.end_time)

    # Human-readable status label
    status_label = booking.get_status_display()

    if event == "requested":
        subject = "Booking Request Received"
        status_message = "Your booking request has been received and is pending approval."
    elif event == "approved":
        subject = "Booking Confirmed"
        status_message = "Your booking has been approved. The email lists the resource, date, time, and purpose so you have a record of the confirmed slot."
    elif event == "rejected":
        subject = "Booking Request Rejected"
        status_message = "Your booking request was not approved."
        if rejection_reason:
            status_message += f"\nReason: {rejection_reason}"
    else:
        raise ValueError(f"Unknown booking email event: '{event}'")

    location_str = getattr(booking.resource, 'location', 'Not specified')

    message = f"""Hello {booking.user.get_full_name() or booking.user.username},

{status_message}

Booking details:
Resource: {resource_name}
Location: {location_str}
Date: {start.strftime('%d %B %Y')}
Time: {start.strftime('%I:%M %p')}–{end.strftime('%I:%M %p')}
Start time: {start.strftime('%I:%M %p')}
End time: {end.strftime('%I:%M %p')}
Purpose: {booking.purpose}
Current status: {status_label}

Please log in to Campus Resource Resolver to view your booking.

Regards,
Campus Resource Resolver
"""

    return send_mail(
        subject=subject,
        message=message,
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[recipient],
        fail_silently=False,
    )

