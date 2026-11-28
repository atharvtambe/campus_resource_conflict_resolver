from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import JsonResponse
from django.utils import timezone
from .models import Notification, NotificationPreference
from .forms import NotificationPreferenceForm


@login_required
def notification_list(request):
    """
    Dedicated Notification Centre with filtering (all, unread, read, booking, maintenance),
    keyword search, and pagination.
    """
    filter_type = request.GET.get('filter', 'all').lower()
    q = request.GET.get('q', '').strip()

    notifications = Notification.objects.filter(recipient=request.user)

    if q:
        notifications = notifications.filter(
            Q(title__icontains=q) | Q(message__icontains=q)
        )

    if filter_type == 'unread':
        notifications = notifications.filter(is_read=False)
    elif filter_type == 'read':
        notifications = notifications.filter(is_read=True)
    elif filter_type == 'booking':
        notifications = notifications.filter(notification_type__startswith='BOOKING_')
    elif filter_type == 'maintenance':
        notifications = notifications.filter(notification_type='MAINTENANCE_SCHEDULED')

    total_unread = Notification.objects.filter(recipient=request.user, is_read=False).count()
    paginator = Paginator(notifications, 12)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    return render(request, 'notifications/notification_list.html', {
        'page_obj': page_obj,
        'current_filter': filter_type,
        'search_q': q,
        'total_unread': total_unread,
        'total_count': notifications.count(),
    })


@login_required
def mark_read(request, pk):
    """
    Marks a single notification as read. Supports both standard POST/GET redirects and AJAX/fetch calls.
    """
    notification = get_object_or_404(Notification, pk=pk, recipient=request.user)
    notification.mark_as_read()

    if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.content_type == 'application/json':
        unread_count = Notification.objects.filter(recipient=request.user, is_read=False).count()
        return JsonResponse({'status': 'ok', 'id': notification.id, 'unread_count': unread_count})

    messages.success(request, "Notification marked as read.")
    next_url = request.POST.get('next') or request.GET.get('next') or 'notifications:list'
    return redirect(next_url)


@login_required
def mark_all_read(request):
    """
    Marks all notifications for the authenticated user as read.
    """
    if request.method == 'POST':
        Notification.objects.filter(recipient=request.user, is_read=False).update(
            is_read=True,
            read_at=timezone.now()
        )
        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            return JsonResponse({'status': 'ok', 'unread_count': 0})
        messages.success(request, "All notifications marked as read.")

    next_url = request.POST.get('next') or request.GET.get('next') or 'notifications:list'
    return redirect(next_url)


@login_required
def delete_notification(request, pk):
    """
    Deletes or dismisses an owned notification.
    """
    notification = get_object_or_404(Notification, pk=pk, recipient=request.user)
    if request.method == 'POST':
        notification.delete()
        if request.headers.get('x-requested-with') == 'XMLHttpRequest':
            unread_count = Notification.objects.filter(recipient=request.user, is_read=False).count()
            return JsonResponse({'status': 'ok', 'unread_count': unread_count})
        messages.success(request, "Notification deleted.")

    next_url = request.POST.get('next') or request.GET.get('next') or 'notifications:list'
    return redirect(next_url)


@login_required
def preferences_view(request):
    """
    User settings view for configuring notification channels and alerts.
    """
    prefs = NotificationPreference.get_for_user(request.user)

    if request.method == 'POST':
        form = NotificationPreferenceForm(request.POST, instance=prefs)
        if form.is_valid():
            form.save()
            messages.success(request, "Your notification preferences have been saved.")
            return redirect('notifications:preferences')
    else:
        form = NotificationPreferenceForm(instance=prefs)

    return render(request, 'notifications/preferences.html', {
        'form': form,
        'prefs': prefs,
    })
