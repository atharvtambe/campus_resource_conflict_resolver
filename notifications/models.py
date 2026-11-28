from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone


class Notification(models.Model):
    class NotificationType(models.TextChoices):
        BOOKING_REQUESTED = 'BOOKING_REQUESTED', 'Booking Requested'
        BOOKING_APPROVED = 'BOOKING_APPROVED', 'Booking Approved'
        BOOKING_REJECTED = 'BOOKING_REJECTED', 'Booking Rejected'
        BOOKING_CANCELLED = 'BOOKING_CANCELLED', 'Booking Cancelled'
        MAINTENANCE_SCHEDULED = 'MAINTENANCE_SCHEDULED', 'Maintenance Scheduled'
        SYSTEM = 'SYSTEM', 'System Notification'

    recipient = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='notifications'
    )
    booking = models.ForeignKey(
        'bookings.Booking',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='notifications'
    )
    notification_type = models.CharField(
        max_length=32,
        choices=NotificationType.choices,
        default=NotificationType.SYSTEM
    )
    title = models.CharField(max_length=255)
    message = models.TextField()
    is_read = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['recipient', 'is_read', '-created_at']),
        ]

    def __str__(self):
        return f"[{self.notification_type}] {self.title} -> {self.recipient.username}"

    def mark_as_read(self):
        if not self.is_read:
            self.is_read = True
            self.read_at = timezone.now()
            self.save(update_fields=['is_read', 'read_at'])


class NotificationPreference(models.Model):
    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name='notification_preferences'
    )
    in_app_enabled = models.BooleanField(
        default=True,
        help_text="Receive in-app real-time notifications."
    )
    email_enabled = models.BooleanField(
        default=True,
        help_text="Receive transactional email alerts."
    )
    reminder_enabled = models.BooleanField(
        default=True,
        help_text="Receive booking reminders and updates."
    )
    maintenance_enabled = models.BooleanField(
        default=True,
        help_text="Receive resource maintenance conflict alerts."
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Preferences for {self.user.username}"

    @classmethod
    def get_for_user(cls, user):
        prefs, _ = cls.objects.get_or_create(user=user)
        return prefs
