"""
REST API URL Routing for Campus Resource Conflict Resolver.
Registers Phase 7 endpoints and the Real-Time Notification endpoints.
"""

from django.urls import path
from . import views

app_name = 'api'

urlpatterns = [
    # 1 & 2. Resources Endpoints
    path('resources/', views.ResourceListAPIView.as_view(), name='resource_list'),
    path('resources/<int:pk>/', views.ResourceDetailAPIView.as_view(), name='resource_detail'),
    path('resources/<int:pk>/availability/', views.ResourceAvailabilityAPIView.as_view(), name='resource_availability'),

    # 4 & 5. Bookings Endpoints
    path('bookings/', views.BookingListCreateAPIView.as_view(), name='booking_list_create'),
    path('bookings/<int:pk>/', views.BookingDetailAPIView.as_view(), name='booking_detail'),

    # 7, 8 & 9. Workflow Action Endpoints
    path('bookings/<int:pk>/cancel/', views.BookingCancelAPIView.as_view(), name='booking_cancel'),
    path('bookings/<int:pk>/approve/', views.BookingApproveAPIView.as_view(), name='booking_approve'),
    path('bookings/<int:pk>/reject/', views.BookingRejectAPIView.as_view(), name='booking_reject'),

    # 10 to 16. Real-Time Notification Endpoints
    path('notifications/', views.NotificationListAPIView.as_view(), name='notification_list'),
    path('notifications/unread-count/', views.NotificationUnreadCountAPIView.as_view(), name='notification_unread_count'),
    path('notifications/<int:pk>/read/', views.NotificationMarkReadAPIView.as_view(), name='notification_mark_read'),
    path('notifications/read-all/', views.NotificationReadAllAPIView.as_view(), name='notification_read_all'),
    path('notifications/<int:pk>/', views.NotificationDeleteAPIView.as_view(), name='notification_delete'),
    path('notifications/preferences/', views.NotificationPreferencesAPIView.as_view(), name='notification_preferences'),
]
