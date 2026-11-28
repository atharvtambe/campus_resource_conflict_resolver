"""
Django REST Framework Serializers for Campus Resource Conflict Resolver.
Phase 7: Resource, Availability, Booking, and BookingHistory serialization with server-side validation.
"""

from rest_framework import serializers
from django.contrib.auth import get_user_model
from django.utils import timezone
from datetime import timedelta

from resources.models import Resource, ResourceBlock, ResourceType
from bookings.models import Booking, BookingStatus, BookingHistory
from bookings.services import (
    get_conflicting_bookings,
    get_conflicting_maintenance_blocks,
)

User = get_user_model()


class UserSimpleSerializer(serializers.ModelSerializer):
    """Minimal user serializer for booking representations."""
    class Meta:
        model = User
        fields = ['id', 'username', 'email', 'first_name', 'last_name']


class ResourceBlockSerializer(serializers.ModelSerializer):
    """Serializer for resource maintenance blackout windows."""
    class Meta:
        model = ResourceBlock
        fields = ['id', 'resource', 'start_time', 'end_time', 'reason', 'created_at']
        read_only_fields = ['id', 'created_at']


class ResourceSerializer(serializers.ModelSerializer):
    """
    Serializer for campus resources (Labs, Classrooms, Seminar Halls, Projectors).
    """
    resource_type_display = serializers.CharField(source='get_resource_type_display', read_only=True)
    maintenance_blocks = ResourceBlockSerializer(many=True, read_only=True)

    class Meta:
        model = Resource
        fields = [
            'id',
            'name',
            'resource_type',
            'resource_type_display',
            'location',
            'capacity',
            'description',
            'is_active',
            'created_at',
            'updated_at',
            'maintenance_blocks',
        ]
        read_only_fields = ['id', 'created_at', 'updated_at', 'maintenance_blocks']


class ResourceAvailabilitySlotSerializer(serializers.Serializer):
    """Represents an active booking or maintenance window on a given date."""
    type = serializers.CharField()  # "BOOKING" or "MAINTENANCE"
    id = serializers.IntegerField(required=False)
    start_time = serializers.DateTimeField()
    end_time = serializers.DateTimeField()
    status = serializers.CharField(required=False)
    label = serializers.CharField()


class BookingHistorySerializer(serializers.ModelSerializer):
    """Immutable audit trail serializer for status transitions."""
    changed_by_username = serializers.CharField(source='changed_by.username', read_only=True, default='System')

    class Meta:
        model = BookingHistory
        fields = [
            'id',
            'booking',
            'changed_by',
            'changed_by_username',
            'old_status',
            'new_status',
            'changed_at',
            'remarks',
        ]
        read_only_fields = ['id', 'changed_at']


class BookingSerializer(serializers.ModelSerializer):
    """
    Full Booking serializer with nested relations and half-open interval conflict validation.
    """
    user = UserSimpleSerializer(read_only=True)
    resource_name = serializers.CharField(source='resource.name', read_only=True)
    resource_location = serializers.CharField(source='resource.location', read_only=True)
    status_display = serializers.CharField(source='get_status_display', read_only=True)
    history = BookingHistorySerializer(many=True, read_only=True)

    class Meta:
        model = Booking
        fields = [
            'id',
            'user',
            'resource',
            'resource_name',
            'resource_location',
            'start_time',
            'end_time',
            'purpose',
            'status',
            'status_display',
            'created_at',
            'updated_at',
            'history',
        ]
        read_only_fields = ['id', 'user', 'status', 'created_at', 'updated_at', 'history']

    def validate(self, attrs):
        """
        Server-side validation implementing Phase 5 & 7 conflict detection rules:
          - start_time < end_time
          - start_time in the future (no retroactive reservations)
          - resource must be active
          - no overlapping maintenance block [start_time, end_time)
          - no overlapping PENDING or APPROVED booking [start_time, end_time)
        """
        resource = attrs.get('resource')
        start_time = attrs.get('start_time')
        end_time = attrs.get('end_time')

        if not resource or not start_time or not end_time:
            return attrs

        if not resource.is_active:
            raise serializers.ValidationError({
                'resource': f"Resource '{resource.name}' is currently inactive or undergoing maintenance."
            })

        if start_time >= end_time:
            raise serializers.ValidationError({
                'end_time': "End time must be strictly after start time."
            })

        if start_time < timezone.now():
            raise serializers.ValidationError({
                'start_time': "Reservations cannot be created for past dates or times."
            })

        # Check maintenance blackout overlaps
        maintenance = get_conflicting_maintenance_blocks(resource, start_time, end_time)
        if maintenance.exists():
            block = maintenance.first()
            raise serializers.ValidationError({
                'non_field_errors': f"Resource is blocked for maintenance: {block.reason} ({block.start_time.strftime('%H:%M')} - {block.end_time.strftime('%H:%M')})."
            })

        # Check existing booking conflicts [start, end)
        exclude_id = self.instance.id if self.instance else None
        conflicts = get_conflicting_bookings(resource, start_time, end_time, exclude_booking_id=exclude_id)
        if conflicts.exists():
            conflict = conflicts.first()
            raise serializers.ValidationError({
                'non_field_errors': f"Slot collision with reservation #{conflict.id} ({conflict.start_time.strftime('%b %d, %H:%M')} - {conflict.end_time.strftime('%H:%M')})."
            })

        return attrs


class BookingActionReasonSerializer(serializers.Serializer):
    """Payload serializer for rejection and cancellation actions."""
    reason = serializers.CharField(required=False, allow_blank=True, max_length=500)


class NotificationSerializer(serializers.ModelSerializer):
    """Serializer for user notifications."""
    notification_type_display = serializers.CharField(source='get_notification_type_display', read_only=True)
    booking_id = serializers.IntegerField(source='booking.id', read_only=True, allow_null=True)

    class Meta:
        from notifications.models import Notification
        model = Notification
        fields = [
            'id',
            'notification_type',
            'notification_type_display',
            'title',
            'message',
            'booking_id',
            'is_read',
            'created_at',
            'read_at',
        ]
        read_only_fields = [
            'id',
            'notification_type',
            'notification_type_display',
            'title',
            'message',
            'booking_id',
            'created_at',
            'read_at',
        ]


class NotificationPreferenceSerializer(serializers.ModelSerializer):
    """Serializer for managing user notification settings."""
    class Meta:
        from notifications.models import NotificationPreference
        model = NotificationPreference
        fields = [
            'in_app_enabled',
            'email_enabled',
            'reminder_enabled',
            'maintenance_enabled',
            'updated_at',
        ]
        read_only_fields = ['updated_at']

