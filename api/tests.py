"""
Comprehensive Automated Test Suite for Phase 7 REST APIs.
Tests all 9 endpoints, HTTP status codes, object-level permissions, and conflict validation.
"""

from rest_framework.test import APITestCase
from rest_framework import status
from django.urls import reverse
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.utils import timezone
from datetime import timedelta

from resources.models import Resource, ResourceBlock, ResourceType
from bookings.models import Booking, BookingStatus, BookingHistory
from campus_resolver.permissions import (
    ROLE_STUDENT, ROLE_RESOURCE_MANAGER, ensure_default_groups
)

User = get_user_model()


class RestApiPhase7Tests(APITestCase):
    def setUp(self):
        ensure_default_groups()

        # Users
        self.student = User.objects.create_user(
            username='alice_api',
            email='alice@campus.edu',
            password='password123'
        )
        self.student.groups.add(Group.objects.get(name=ROLE_STUDENT))

        self.student2 = User.objects.create_user(
            username='bob_api',
            email='bob@campus.edu',
            password='password123'
        )
        self.student2.groups.add(Group.objects.get(name=ROLE_STUDENT))

        self.manager = User.objects.create_user(
            username='charlie_api_manager',
            email='charlie@campus.edu',
            password='password123'
        )
        self.manager.groups.add(Group.objects.get(name=ROLE_RESOURCE_MANAGER))

        # Resources
        self.resource1 = Resource.objects.create(
            name="Computer Lab 1",
            resource_type=ResourceType.LAB,
            location="Engineering Block, Room 101",
            capacity=30,
            is_active=True
        )
        self.resource2 = Resource.objects.create(
            name="Auditorium A",
            resource_type=ResourceType.SEMINAR_HALL,
            location="Admin Block",
            capacity=200,
            is_active=True
        )
        self.inactive_resource = Resource.objects.create(
            name="Physics Darkroom",
            resource_type=ResourceType.LAB,
            location="Science Block",
            capacity=10,
            is_active=False
        )

        self.start_time = timezone.now() + timedelta(days=2, hours=10)
        self.end_time = self.start_time + timedelta(hours=2)

    # -----------------------------------------------------------------------
    # Endpoint 1: GET /api/resources/
    # -----------------------------------------------------------------------
    def test_list_resources_authenticated(self):
        self.client.force_authenticate(user=self.student)
        url = reverse('api:resource_list')
        response = self.client.get(url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        # Regular students only see active resources
        names = [r['name'] for r in response.data['results']]
        self.assertIn("Computer Lab 1", names)
        self.assertIn("Auditorium A", names)
        self.assertNotIn("Physics Darkroom", names)

    def test_list_resources_search_and_filter(self):
        self.client.force_authenticate(user=self.student)
        url = reverse('api:resource_list')

        # Filter by type
        res_type = self.client.get(f"{url}?type=SEMINAR_HALL")
        self.assertEqual(len(res_type.data['results']), 1)
        self.assertEqual(res_type.data['results'][0]['name'], "Auditorium A")

        # Search by query
        res_search = self.client.get(f"{url}?q=Lab")
        self.assertEqual(len(res_search.data['results']), 1)
        self.assertEqual(res_search.data['results'][0]['name'], "Computer Lab 1")

    def test_list_resources_unauthenticated(self):
        url = reverse('api:resource_list')
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    # -----------------------------------------------------------------------
    # Endpoint 2: GET /api/resources/<id>/
    # -----------------------------------------------------------------------
    def test_retrieve_resource_detail(self):
        self.client.force_authenticate(user=self.student)
        url = reverse('api:resource_detail', kwargs={'pk': self.resource1.id})
        response = self.client.get(url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['id'], self.resource1.id)
        self.assertEqual(response.data['name'], "Computer Lab 1")
        self.assertEqual(response.data['capacity'], 30)

    # -----------------------------------------------------------------------
    # Endpoint 3: GET /api/resources/<id>/availability/
    # -----------------------------------------------------------------------
    def test_resource_availability(self):
        self.client.force_authenticate(user=self.student)
        # Create an existing booking
        Booking.objects.create(
            user=self.student,
            resource=self.resource1,
            start_time=self.start_time,
            end_time=self.end_time,
            purpose="Existing Lecture",
            status=BookingStatus.APPROVED
        )

        url = reverse('api:resource_availability', kwargs={'pk': self.resource1.id})
        date_param = self.start_time.strftime('%Y-%m-%d')
        response = self.client.get(f"{url}?date={date_param}")

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['resource_id'], self.resource1.id)
        self.assertEqual(response.data['total_busy_slots'], 1)
        self.assertEqual(response.data['slots'][0]['type'], 'BOOKING')

    # -----------------------------------------------------------------------
    # Endpoint 4 & 5: GET /api/bookings/ & POST /api/bookings/
    # -----------------------------------------------------------------------
    def test_create_booking_success(self):
        self.client.force_authenticate(user=self.student)
        url = reverse('api:booking_list_create')
        payload = {
            'resource': self.resource1.id,
            'start_time': self.start_time.isoformat(),
            'end_time': self.end_time.isoformat(),
            'purpose': 'Machine Learning Lab Session'
        }
        response = self.client.post(url, payload)

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertEqual(response.data['status'], 'PENDING')
        self.assertEqual(response.data['resource_name'], "Computer Lab 1")
        self.assertEqual(response.data['user']['username'], "alice_api")

    def test_create_booking_conflict_rejected(self):
        # Create initial booking
        Booking.objects.create(
            user=self.student,
            resource=self.resource1,
            start_time=self.start_time,
            end_time=self.end_time,
            purpose="Existing Booking",
            status=BookingStatus.PENDING
        )

        # Attempt overlapping booking by student2
        self.client.force_authenticate(user=self.student2)
        url = reverse('api:booking_list_create')
        overlap_payload = {
            'resource': self.resource1.id,
            'start_time': (self.start_time + timedelta(minutes=30)).isoformat(),
            'end_time': (self.end_time + timedelta(minutes=30)).isoformat(),
            'purpose': 'Overlapping collision'
        }
        response = self.client.post(url, overlap_payload)

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue('non_field_errors' in response.data or 'detail' in response.data)

    def test_list_bookings_object_isolation(self):
        # Create bookings for student 1 and student 2
        bk1 = Booking.objects.create(
            user=self.student,
            resource=self.resource1,
            start_time=self.start_time,
            end_time=self.end_time,
            purpose="Alice's booking",
            status=BookingStatus.PENDING
        )
        bk2 = Booking.objects.create(
            user=self.student2,
            resource=self.resource2,
            start_time=self.start_time,
            end_time=self.end_time,
            purpose="Bob's booking",
            status=BookingStatus.PENDING
        )

        # Student 1 only sees Alice's booking
        self.client.force_authenticate(user=self.student)
        url = reverse('api:booking_list_create')
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        ids = [b['id'] for b in response.data['results']]
        self.assertIn(bk1.id, ids)
        self.assertNotIn(bk2.id, ids)

        # Manager sees all bookings
        self.client.force_authenticate(user=self.manager)
        response_mgr = self.client.get(url)
        mgr_ids = [b['id'] for b in response_mgr.data['results']]
        self.assertIn(bk1.id, mgr_ids)
        self.assertIn(bk2.id, mgr_ids)

    # -----------------------------------------------------------------------
    # Endpoint 6: GET /api/bookings/<id>/
    # -----------------------------------------------------------------------
    def test_retrieve_booking_permissions(self):
        bk = Booking.objects.create(
            user=self.student,
            resource=self.resource1,
            start_time=self.start_time,
            end_time=self.end_time,
            purpose="Alice Private Booking",
            status=BookingStatus.PENDING
        )

        url = reverse('api:booking_detail', kwargs={'pk': bk.id})

        # Owner can view
        self.client.force_authenticate(user=self.student)
        resp_owner = self.client.get(url)
        self.assertEqual(resp_owner.status_code, status.HTTP_200_OK)

        # Other student is Forbidden (object-level permission)
        self.client.force_authenticate(user=self.student2)
        resp_forbidden = self.client.get(url)
        self.assertEqual(resp_forbidden.status_code, status.HTTP_403_FORBIDDEN)

        # Manager can view
        self.client.force_authenticate(user=self.manager)
        resp_mgr = self.client.get(url)
        self.assertEqual(resp_mgr.status_code, status.HTTP_200_OK)

    # -----------------------------------------------------------------------
    # Endpoint 7: POST /api/bookings/<id>/cancel/
    # -----------------------------------------------------------------------
    def test_cancel_booking(self):
        bk = Booking.objects.create(
            user=self.student,
            resource=self.resource1,
            start_time=self.start_time,
            end_time=self.end_time,
            purpose="To be cancelled",
            status=BookingStatus.PENDING
        )

        self.client.force_authenticate(user=self.student)
        url = reverse('api:booking_cancel', kwargs={'pk': bk.id})
        response = self.client.post(url, {'reason': 'Class dismissed early'})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['status'], 'CANCELLED')
        bk.refresh_from_db()
        self.assertEqual(bk.status, BookingStatus.CANCELLED)

    # -----------------------------------------------------------------------
    # Endpoint 8 & 9: POST /api/bookings/<id>/approve/ & /reject/
    # -----------------------------------------------------------------------
    def test_approve_booking_manager_only(self):
        bk = Booking.objects.create(
            user=self.student,
            resource=self.resource1,
            start_time=self.start_time,
            end_time=self.end_time,
            purpose="Pending Approval",
            status=BookingStatus.PENDING
        )

        url = reverse('api:booking_approve', kwargs={'pk': bk.id})

        # Student cannot approve (Forbidden)
        self.client.force_authenticate(user=self.student)
        resp_student = self.client.post(url)
        self.assertEqual(resp_student.status_code, status.HTTP_403_FORBIDDEN)

        # Manager can approve
        self.client.force_authenticate(user=self.manager)
        resp_mgr = self.client.post(url, {'reason': 'Approved by Department Head'})
        self.assertEqual(resp_mgr.status_code, status.HTTP_200_OK)
        self.assertEqual(resp_mgr.data['status'], 'APPROVED')
        bk.refresh_from_db()
        self.assertEqual(bk.status, BookingStatus.APPROVED)

    def test_reject_booking_manager(self):
        bk = Booking.objects.create(
            user=self.student,
            resource=self.resource1,
            start_time=self.start_time,
            end_time=self.end_time,
            purpose="Pending Request",
            status=BookingStatus.PENDING
        )

        url = reverse('api:booking_reject', kwargs={'pk': bk.id})

        self.client.force_authenticate(user=self.manager)
        response = self.client.post(url, {'reason': 'Renovation scheduled'})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['status'], 'REJECTED')
        bk.refresh_from_db()
        self.assertEqual(bk.status, BookingStatus.REJECTED)


class NotificationApiTests(APITestCase):
    def setUp(self):
        self.user1 = User.objects.create_user(username='alice_notif', password='Password123!', email='alice@campus.edu')
        self.user2 = User.objects.create_user(username='bob_notif', password='Password123!', email='bob@campus.edu')

        from notifications.models import Notification, NotificationPreference
        self.notif1 = Notification.objects.create(
            recipient=self.user1,
            notification_type=Notification.NotificationType.BOOKING_REQUESTED,
            title="Alice Booking 1",
            message="Alice booking details 1",
            is_read=False
        )
        self.notif2 = Notification.objects.create(
            recipient=self.user1,
            notification_type=Notification.NotificationType.BOOKING_APPROVED,
            title="Alice Booking 2",
            message="Alice booking details 2",
            is_read=True
        )
        self.notif3 = Notification.objects.create(
            recipient=self.user2,
            notification_type=Notification.NotificationType.BOOKING_REQUESTED,
            title="Bob Alert",
            message="Bob secret alert",
            is_read=False
        )

    def test_list_notifications_isolated_per_user(self):
        self.client.force_authenticate(user=self.user1)
        url = reverse('api:notification_list')
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        
        # User 1 should only see their 2 notifications
        results = response.data.get('results', response.data)
        self.assertEqual(len(results), 2)
        titles = [r['title'] for r in results]
        self.assertIn("Alice Booking 1", titles)
        self.assertNotIn("Bob Alert", titles)

    def test_filter_notifications_by_unread(self):
        self.client.force_authenticate(user=self.user1)
        url = reverse('api:notification_list') + '?filter=unread'
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        results = response.data.get('results', response.data)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]['title'], "Alice Booking 1")

    def test_unread_count_api(self):
        self.client.force_authenticate(user=self.user1)
        url = reverse('api:notification_unread_count')
        response = self.client.get(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['unread_count'], 1)

    def test_mark_single_notification_read_api(self):
        self.client.force_authenticate(user=self.user1)
        url = reverse('api:notification_mark_read', kwargs={'pk': self.notif1.id})
        response = self.client.post(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['unread_count'], 0)
        self.notif1.refresh_from_db()
        self.assertTrue(self.notif1.is_read)

    def test_mark_all_read_api(self):
        self.client.force_authenticate(user=self.user1)
        url = reverse('api:notification_read_all')
        response = self.client.post(url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['unread_count'], 0)

    def test_delete_notification_api(self):
        self.client.force_authenticate(user=self.user1)
        url = reverse('api:notification_delete', kwargs={'pk': self.notif1.id})
        response = self.client.delete(url)
        self.assertEqual(response.status_code, status.HTTP_204_NO_CONTENT)

        # Cannot delete other user's notification
        url_bob = reverse('api:notification_delete', kwargs={'pk': self.notif3.id})
        res_bob = self.client.delete(url_bob)
        self.assertEqual(res_bob.status_code, status.HTTP_404_NOT_FOUND)

    def test_get_and_patch_preferences_api(self):
        self.client.force_authenticate(user=self.user1)
        url = reverse('api:notification_preferences')
        
        get_res = self.client.get(url)
        self.assertEqual(get_res.status_code, status.HTTP_200_OK)
        self.assertTrue(get_res.data['in_app_enabled'])
        self.assertTrue(get_res.data['email_enabled'])

        patch_res = self.client.patch(url, {'email_enabled': False, 'maintenance_enabled': False})
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.assertFalse(patch_res.data['email_enabled'])
        self.assertFalse(patch_res.data['maintenance_enabled'])

