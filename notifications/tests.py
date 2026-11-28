from django.test import TestCase, Client
from django.contrib.auth.models import User
from django.utils import timezone
from datetime import timedelta

from resources.models import Resource, ResourceType, ResourceBlock
from bookings.models import Booking, BookingStatus
from notifications.models import Notification, NotificationPreference
from notifications.services import (
    create_notification,
    notify_booking_created,
    notify_booking_approved,
    notify_booking_rejected,
    notify_booking_cancelled,
    notify_maintenance_scheduled,
)


class NotificationModelAndServiceTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='student1', password='Password123!', email='student1@test.com')
        self.other_user = User.objects.create_user(username='student2', password='Password123!', email='student2@test.com')
        self.admin = User.objects.create_superuser(username='admin_user', password='Password123!', email='admin@test.com')

        self.resource = Resource.objects.create(
            name="Lab 101",
            resource_type=ResourceType.LAB,
            location="Engineering Block",
            capacity=30
        )

        now = timezone.now() + timedelta(days=1)
        self.booking = Booking.objects.create(
            user=self.user,
            resource=self.resource,
            start_time=now,
            end_time=now + timedelta(hours=2),
            purpose="AI Practical Exam"
        )

    def test_notification_creation_and_mark_as_read(self):
        notif = create_notification(
            recipient=self.user,
            notification_type=Notification.NotificationType.BOOKING_APPROVED,
            title="Booking Confirmed",
            message="Your reservation was confirmed.",
            booking=self.booking
        )
        self.assertIsNotNone(notif)
        self.assertFalse(notif.is_read)
        self.assertIsNone(notif.read_at)

        # Mark read
        notif.mark_as_read()
        notif.refresh_from_db()
        self.assertTrue(notif.is_read)
        self.assertIsNotNone(notif.read_at)

    def test_notification_preference_suppression(self):
        prefs = NotificationPreference.get_for_user(self.user)
        prefs.in_app_enabled = False
        prefs.save()

        notif = create_notification(
            recipient=self.user,
            notification_type=Notification.NotificationType.BOOKING_APPROVED,
            title="Suppressed Alert",
            message="Should not be created because in_app_enabled is False"
        )
        self.assertIsNone(notif)

    def test_maintenance_notification_suppression_when_disabled(self):
        prefs = NotificationPreference.get_for_user(self.user)
        prefs.maintenance_enabled = False
        prefs.save()

        notif = create_notification(
            recipient=self.user,
            notification_type=Notification.NotificationType.MAINTENANCE_SCHEDULED,
            title="Maintenance Alert",
            message="Maintenance alert"
        )
        self.assertIsNone(notif)

    def test_booking_workflow_notification_triggers(self):
        # 1. Booking created trigger
        notify_booking_created(self.booking)
        self.assertTrue(Notification.objects.filter(recipient=self.user, notification_type=Notification.NotificationType.BOOKING_REQUESTED).exists())

        # 2. Booking approved trigger
        notify_booking_approved(self.booking)
        self.assertTrue(Notification.objects.filter(recipient=self.user, notification_type=Notification.NotificationType.BOOKING_APPROVED).exists())

        # 3. Booking rejected trigger
        notify_booking_rejected(self.booking, reason="Room under renovation")
        self.assertTrue(Notification.objects.filter(recipient=self.user, notification_type=Notification.NotificationType.BOOKING_REJECTED).exists())

        # 4. Booking cancelled trigger
        notify_booking_cancelled(self.booking, cancelled_by=self.admin)
        self.assertTrue(Notification.objects.filter(recipient=self.user, notification_type=Notification.NotificationType.BOOKING_CANCELLED).exists())

    def test_maintenance_scheduled_alert_triggers_affected_bookings(self):
        block = ResourceBlock.objects.create(
            resource=self.resource,
            start_time=self.booking.start_time - timedelta(minutes=30),
            end_time=self.booking.end_time + timedelta(minutes=30),
            reason="Power line maintenance",
            created_by=self.admin
        )
        notify_maintenance_scheduled(block)

        self.assertTrue(Notification.objects.filter(
            recipient=self.user,
            notification_type=Notification.NotificationType.MAINTENANCE_SCHEDULED
        ).exists())


class NotificationViewsTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = User.objects.create_user(username='tester_user', password='Password123!', email='tester@test.com')
        self.client.login(username='tester_user', password='Password123!')

        self.n1 = Notification.objects.create(
            recipient=self.user,
            notification_type=Notification.NotificationType.BOOKING_REQUESTED,
            title="Request 1",
            message="Message 1"
        )
        self.n2 = Notification.objects.create(
            recipient=self.user,
            notification_type=Notification.NotificationType.BOOKING_APPROVED,
            title="Request 2",
            message="Message 2"
        )

    def test_notification_centre_view(self):
        response = self.client.get('/notifications/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Notification Centre")
        self.assertContains(response, "Request 1")
        self.assertContains(response, "Request 2")

    def test_filter_unread_and_read(self):
        self.n1.mark_as_read()

        # Unread filter: only n2 in page_obj
        res_unread = self.client.get('/notifications/?filter=unread')
        self.assertEqual(res_unread.status_code, 200)
        self.assertIn(self.n2, res_unread.context['page_obj'])
        self.assertNotIn(self.n1, res_unread.context['page_obj'])

        # Read filter: only n1 in page_obj
        res_read = self.client.get('/notifications/?filter=read')
        self.assertEqual(res_read.status_code, 200)
        self.assertIn(self.n1, res_read.context['page_obj'])
        self.assertNotIn(self.n2, res_read.context['page_obj'])

    def test_mark_single_read_action(self):
        response = self.client.post(f'/notifications/{self.n2.id}/read/', HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        self.n2.refresh_from_db()
        self.assertTrue(self.n2.is_read)

    def test_mark_all_read_action(self):
        response = self.client.post('/notifications/read-all/', HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Notification.objects.filter(recipient=self.user, is_read=False).count(), 0)

    def test_delete_notification(self):
        response = self.client.post(f'/notifications/{self.n1.id}/delete/')
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Notification.objects.filter(id=self.n1.id).exists())

    def test_preferences_view_get_and_post(self):
        get_res = self.client.get('/notifications/preferences/')
        self.assertEqual(get_res.status_code, 200)
        self.assertContains(get_res, "Notification Preferences")

        post_res = self.client.post('/notifications/preferences/', {
            'in_app_enabled': True,
            'email_enabled': False,
            'reminder_enabled': True,
            'maintenance_enabled': False,
        })
        self.assertEqual(post_res.status_code, 302)
        prefs = NotificationPreference.get_for_user(self.user)
        self.assertFalse(prefs.email_enabled)
        self.assertFalse(prefs.maintenance_enabled)
        self.assertTrue(prefs.in_app_enabled)
