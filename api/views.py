"""
Django REST Framework API Views for Campus Resource Conflict Resolver.
Implements the 9 planned endpoints from Phase 7 of the project roadmap:
  1. GET  /api/resources/                     - List resources (with filtering & search)
  2. GET  /api/resources/<id>/                - View single resource
  3. GET  /api/resources/<id>/availability/   - Check date-specific availability schedule
  4. GET  /api/bookings/                      - List bookings visible to authenticated user
  5. POST /api/bookings/                      - Create booking request (atomic & conflict-checked)
  6. GET  /api/bookings/<id>/                 - View permitted booking & history
  7. POST /api/bookings/<id>/cancel/          - Cancel an eligible booking
  8. POST /api/bookings/<id>/approve/         - Approve a request with permission
  9. POST /api/bookings/<id>/reject/          - Reject a request with permission
"""

from rest_framework import generics, status, views, permissions
from rest_framework.response import Response
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.db.models import Q
from datetime import datetime, time, timedelta
import logging

from resources.models import Resource, ResourceBlock
from bookings.models import Booking, BookingStatus, BookingHistory
from bookings.services import (
    create_booking_atomic,
    approve_booking_atomic,
    reject_booking_atomic,
    cancel_booking_atomic,
    send_booking_email,
    BookingConflictError,
    BookingError,
)
from campus_resolver.permissions import is_resource_manager, is_admin_or_staff
from .serializers import (
    ResourceSerializer,
    BookingSerializer,
    BookingHistorySerializer,
    BookingActionReasonSerializer,
    ResourceAvailabilitySlotSerializer,
)
from .permissions import (
    IsOwnerOrManager,
    CanCancelBookingPermission,
    CanManageBookingPermission,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# 1 & 2. Resource Listing & Retrieval
# ---------------------------------------------------------------------------

class ResourceListAPIView(generics.ListAPIView):
    """
    GET /api/resources/
    Lists campus facilities with optional query filters:
      ?q=keyword
      ?type=LAB|CLASSROOM|SEMINAR_HALL|PROJECTOR
      ?location=Building
      ?min_capacity=30
      ?status=active|inactive (managers only)
    """
    serializer_class = ResourceSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        qs = Resource.objects.all().order_by('name')
        user = self.request.user

        # Non-managers only see active resources by default
        if not is_resource_manager(user):
            qs = qs.filter(is_active=True)
        else:
            status_param = self.request.query_params.get('status')
            if status_param == 'active':
                qs = qs.filter(is_active=True)
            elif status_param == 'inactive':
                qs = qs.filter(is_active=False)

        # Keyword search
        q = self.request.query_params.get('q')
        if q:
            qs = qs.filter(Q(name__icontains=q) | Q(location__icontains=q) | Q(description__icontains=q))

        # Category
        res_type = self.request.query_params.get('type')
        if res_type:
            qs = qs.filter(resource_type=res_type)

        # Location
        location = self.request.query_params.get('location')
        if location:
            qs = qs.filter(location__icontains=location)

        # Min capacity
        min_cap = self.request.query_params.get('min_capacity')
        if min_cap and min_cap.isdigit():
            qs = qs.filter(capacity__gte=int(min_cap))

        return qs


class ResourceDetailAPIView(generics.RetrieveAPIView):
    """
    GET /api/resources/<id>/
    Retrieves full details of a single resource.
    """
    queryset = Resource.objects.all()
    serializer_class = ResourceSerializer
    permission_classes = [permissions.IsAuthenticated]


# ---------------------------------------------------------------------------
# 3. Resource Availability Endpoint
# ---------------------------------------------------------------------------

class ResourceAvailabilityAPIView(views.APIView):
    """
    GET /api/resources/<id>/availability/?date=YYYY-MM-DD
    Returns all booked and maintenance intervals for the given date,
    plus overall open/closed status.
    """
    permission_classes = [permissions.IsAuthenticated]

    def get(self, request, pk):
        resource = get_object_or_404(Resource, pk=pk)

        date_str = request.query_params.get('date')
        if date_str:
            target_date = parse_date(date_str)
            if not target_date:
                return Response({'error': 'Invalid date format. Expected YYYY-MM-DD.'}, status=status.HTTP400_BAD_REQUEST)
        else:
            target_date = timezone.localdate()

        day_start = timezone.make_aware(datetime.combine(target_date, time.min))
        day_end = timezone.make_aware(datetime.combine(target_date, time.max))

        # Active reservations for this date
        bookings = Booking.objects.filter(
            resource=resource,
            start_time__lt=day_end,
            end_time__gt=day_start,
            status__in=[BookingStatus.PENDING, BookingStatus.APPROVED]
        ).select_related('user').order_by('start_time')

        # Maintenance blackouts for this date
        blocks = ResourceBlock.objects.filter(
            resource=resource,
            start_time__lt=day_end,
            end_time__gt=day_start
        ).order_by('start_time')

        slots = []
        for blk in blocks:
            slots.append({
                'type': 'MAINTENANCE',
                'id': blk.id,
                'start_time': blk.start_time,
                'end_time': blk.end_time,
                'label': f"Maintenance: {blk.reason}",
            })

        for bk in bookings:
            slots.append({
                'type': 'BOOKING',
                'id': bk.id,
                'start_time': bk.start_time,
                'end_time': bk.end_time,
                'status': bk.status,
                'label': f"Reserved ({bk.get_status_display()}) - {bk.purpose}",
            })

        # Sort combined intervals chronologically
        slots.sort(key=lambda s: s['start_time'])

        return Response({
            'resource_id': resource.id,
            'resource_name': resource.name,
            'date': target_date.isoformat(),
            'is_active': resource.is_active,
            'total_busy_slots': len(slots),
            'slots': slots,
        })


# ---------------------------------------------------------------------------
# 4 & 5. Booking List & Create
# ---------------------------------------------------------------------------

class BookingListCreateAPIView(generics.ListCreateAPIView):
    """
    GET  /api/bookings/ - List bookings visible to authenticated user (own bookings, or all for managers)
    POST /api/bookings/ - Create booking request using concurrency-safe atomic logic
    """
    serializer_class = BookingSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        user = self.request.user
        qs = Booking.objects.select_related('resource', 'user').prefetch_related('history').order_by('-created_at')

        # Resource managers see all bookings; standard users only see their own
        if not is_resource_manager(user):
            qs = qs.filter(user=user)

        # Status filter (?status=PENDING|APPROVED|CANCELLED|REJECTED)
        status_param = self.request.query_params.get('status')
        if status_param and status_param.upper() in BookingStatus.values:
            qs = qs.filter(status=status_param.upper())

        # Resource filter (?resource=<id>)
        resource_id = self.request.query_params.get('resource')
        if resource_id and resource_id.isdigit():
            qs = qs.filter(resource_id=int(resource_id))

        return qs

    def perform_create(self, serializer):
        """
        Executes concurrency-safe atomic booking creation via services layer.
        """
        validated_data = serializer.validated_data
        try:
            booking = create_booking_atomic(
                user=self.request.user,
                resource=validated_data['resource'],
                start_time=validated_data['start_time'],
                end_time=validated_data['end_time'],
                purpose=validated_data['purpose'],
                remarks="Created via REST API"
            )

            # Trigger email notification
            try:
                send_booking_email(booking, "requested")
            except Exception as mail_err:
                logger.error(f"API email notification failed for booking #{booking.id}: {mail_err}")

            serializer.instance = booking
        except (BookingConflictError, BookingError) as e:
            from rest_framework.exceptions import ValidationError
            raise ValidationError({'detail': str(e)})


# ---------------------------------------------------------------------------
# 6. Booking Detail
# ---------------------------------------------------------------------------

class BookingDetailAPIView(generics.RetrieveAPIView):
    """
    GET /api/bookings/<id>/
    Retrieves full details of a permitted booking, including its immutable audit history.
    Enforces object-level permission (Owner or Resource Manager).
    """
    queryset = Booking.objects.select_related('resource', 'user').prefetch_related('history')
    serializer_class = BookingSerializer
    permission_classes = [permissions.IsAuthenticated, IsOwnerOrManager]


# ---------------------------------------------------------------------------
# 7. Cancel Booking
# ---------------------------------------------------------------------------

class BookingCancelAPIView(views.APIView):
    """
    POST /api/bookings/<id>/cancel/
    Cancels an eligible booking (owner can cancel PENDING/APPROVED; managers can cancel any).
    Payload (optional): {"reason": "Class cancelled"}
    """
    permission_classes = [permissions.IsAuthenticated, CanCancelBookingPermission]

    def post(self, request, pk):
        booking = get_object_or_404(Booking, pk=pk)
        self.check_object_permissions(request, booking)

        serializer = BookingActionReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        reason = serializer.validated_data.get('reason', '')

        try:
            updated_booking = cancel_booking_atomic(
                booking_id=booking.id,
                cancelled_by=request.user,
                reason=reason
            )
            return Response(
                BookingSerializer(updated_booking).data,
                status=status.HTTP_200_OK
            )
        except BookingError as e:
            return Response({'detail': str(e)}, status=status.HTTP_400_BAD_REQUEST)


# ---------------------------------------------------------------------------
# 8. Approve Booking
# ---------------------------------------------------------------------------

class BookingApproveAPIView(views.APIView):
    """
    POST /api/bookings/<id>/approve/
    Approves a pending booking with permission checks and concurrency locking.
    Payload (optional): {"reason": "Approved by dept head"}
    """
    permission_classes = [permissions.IsAuthenticated, CanManageBookingPermission]

    def post(self, request, pk):
        booking = get_object_or_404(Booking, pk=pk)
        self.check_object_permissions(request, booking)

        serializer = BookingActionReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        remarks = serializer.validated_data.get('reason', '')
        if not remarks:
            remarks = f"Approved via API by {request.user.username}"

        try:
            updated_booking = approve_booking_atomic(
                booking_id=booking.id,
                approved_by=request.user,
                remarks=remarks
            )

            # Trigger email notification
            try:
                send_booking_email(updated_booking, "approved")
            except Exception as mail_err:
                logger.error(f"Approval email failed for #{booking.id}: {mail_err}")

            return Response(
                BookingSerializer(updated_booking).data,
                status=status.HTTP_200_OK
            )
        except BookingConflictError as e:
            return Response({'detail': str(e), 'conflict': True}, status=status.HTTP_409_CONFLICT)
        except BookingError as e:
            return Response({'detail': str(e)}, status=status.HTTP_400_BAD_REQUEST)


# ---------------------------------------------------------------------------
# 9. Reject Booking
# ---------------------------------------------------------------------------

class BookingRejectAPIView(views.APIView):
    """
    POST /api/bookings/<id>/reject/
    Rejects a booking request with an optional reason.
    Payload (optional): {"reason": "Overlapping schedule with faculty exam"}
    """
    permission_classes = [permissions.IsAuthenticated, CanManageBookingPermission]

    def post(self, request, pk):
        booking = get_object_or_404(Booking, pk=pk)
        self.check_object_permissions(request, booking)

        serializer = BookingActionReasonSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        reason = serializer.validated_data.get('reason', '')
        remarks = f"Rejected via API by {request.user.username}."
        if reason:
            remarks += f" Reason: {reason}"

        try:
            updated_booking = reject_booking_atomic(
                booking_id=booking.id,
                rejected_by=request.user,
                reason=remarks
            )

            # Trigger email notification
            try:
                send_booking_email(updated_booking, "rejected", rejection_reason=reason)
            except Exception as mail_err:
                logger.error(f"Rejection email failed for #{booking.id}: {mail_err}")

            return Response(
                BookingSerializer(updated_booking).data,
                status=status.HTTP_200_OK
            )
        except BookingError as e:
            return Response({'detail': str(e)}, status=status.HTTP_400_BAD_REQUEST)
