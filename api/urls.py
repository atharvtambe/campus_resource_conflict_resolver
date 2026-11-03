"""
REST API URL Routing for Campus Resource Conflict Resolver.
Registers the 9 endpoints planned in Phase 7 of the project guide.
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
]
