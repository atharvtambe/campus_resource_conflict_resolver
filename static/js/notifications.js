/**
 * Campus Resource Conflict Resolver - Real-Time Notifications Engine
 * Handles WebSocket connection, live unread badges, toast alerts, and polling fallback.
 */

(function () {
    'use strict';

    // Only run for authenticated users
    const badgeEl = document.getElementById('notificationBadge');
    const dropdownList = document.getElementById('notificationDropdownList');
    const toastContainer = document.getElementById('notificationToastContainer');

    if (!badgeEl) return;

    let socket = null;
    let reconnectTimeout = null;
    let pollingInterval = null;

    function getCsrfToken() {
        const meta = document.querySelector('meta[name="csrf-token"]');
        if (meta) return meta.getAttribute('content');
        const cookie = document.cookie.split('; ').find(row => row.startsWith('csrftoken='));
        return cookie ? cookie.split('=')[1] : '';
    }

    function updateBadge(count) {
        const num = parseInt(count, 10) || 0;
        if (num > 0) {
            badgeEl.textContent = num > 99 ? '99+' : num;
            badgeEl.style.display = 'inline-block';
        } else {
            badgeEl.textContent = '0';
            badgeEl.style.display = 'none';
        }
    }

    function showToast(notification) {
        if (!toastContainer) return;

        const toastId = 'toast-' + (notification.id || Date.now());
        const toastEl = document.createElement('div');
        toastEl.className = 'toast align-items-center text-white border-0 mb-2 shadow-lg';
        toastEl.id = toastId;
        toastEl.setAttribute('role', 'alert');
        toastEl.setAttribute('aria-live', 'assertive');
        toastEl.setAttribute('aria-atomic', 'true');
        toastEl.style.background = 'rgba(15, 23, 42, 0.95)';
        toastEl.style.backdropFilter = 'blur(12px)';
        toastEl.style.border = '1px solid rgba(255, 255, 255, 0.15)';
        toastEl.style.borderRadius = '12px';

        let icon = 'bi-bell-fill text-warning';
        if (notification.notification_type === 'BOOKING_APPROVED') icon = 'bi-check-circle-fill text-success';
        else if (notification.notification_type === 'BOOKING_REJECTED') icon = 'bi-x-circle-fill text-danger';
        else if (notification.notification_type === 'MAINTENANCE_SCHEDULED') icon = 'bi-exclamation-triangle-fill text-warning';
        else if (notification.notification_type === 'BOOKING_CANCELLED') icon = 'bi-dash-circle-fill text-secondary';

        toastEl.innerHTML = `
            <div class="d-flex">
                <div class="toast-body d-flex align-items-start gap-2 py-3 px-3">
                    <i class="bi ${icon} fs-5 mt-1"></i>
                    <div>
                        <strong class="d-block text-white mb-1">${notification.title || 'Notification'}</strong>
                        <div class="small text-light opacity-75">${notification.message || ''}</div>
                        <a href="/notifications/" class="btn btn-sm btn-link text-warning p-0 mt-1 text-decoration-none">View in Centre &rarr;</a>
                    </div>
                </div>
                <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast" aria-label="Close"></button>
            </div>
        `;

        toastContainer.appendChild(toastEl);
        if (window.bootstrap && window.bootstrap.Toast) {
            const bsToast = new window.bootstrap.Toast(toastEl, { delay: 6000 });
            bsToast.show();
        }
    }

    function prependDropdownItem(notification) {
        if (!dropdownList) return;
        const emptyState = dropdownList.querySelector('.empty-notifications-placeholder');
        if (emptyState) emptyState.remove();

        const item = document.createElement('div');
        item.className = 'px-3 py-2 border-bottom border-secondary border-opacity-25 notification-dropdown-row unread';
        item.style.backgroundColor = 'rgba(255, 255, 255, 0.03)';
        item.innerHTML = `
            <div class="d-flex justify-content-between align-items-start gap-2">
                <strong class="text-white small">${notification.title}</strong>
                <span class="badge bg-warning text-dark" style="font-size: 0.65rem;">New</span>
            </div>
            <div class="small text-light opacity-75 text-truncate" style="max-width: 260px;">${notification.message}</div>
        `;
        dropdownList.prepend(item);
    }

    function initWebSocket() {
        const protocol = window.location.protocol === 'https:' ? 'wss://' : 'ws://';
        const wsUrl = `${protocol}${window.location.host}/ws/notifications/`;

        try {
            socket = new WebSocket(wsUrl);

            socket.onopen = function () {
                console.log('[Channels] WebSocket connected to real-time notification engine.');
                if (pollingInterval) {
                    clearInterval(pollingInterval);
                    pollingInterval = null;
                }
            };

            socket.onmessage = function (event) {
                try {
                    const data = JSON.parse(event.data);
                    if (data.type === 'connection_established') {
                        updateBadge(data.unread_count);
                    } else if (data.type === 'notification') {
                        const notif = data.data;
                        updateBadge(notif.unread_count);
                        showToast(notif);
                        prependDropdownItem(notif);
                    } else if (data.type === 'notification_read') {
                        updateBadge(data.unread_count);
                    }
                } catch (err) {
                    console.error('[Channels] Error parsing notification frame:', err);
                }
            };

            socket.onclose = function (e) {
                console.warn('[Channels] WebSocket closed. Reconnecting in 5s...', e.reason);
                startPollingFallback();
                clearTimeout(reconnectTimeout);
                reconnectTimeout = setTimeout(initWebSocket, 5000);
            };

            socket.onerror = function (err) {
                console.warn('[Channels] WebSocket encountered error:', err);
                socket.close();
            };
        } catch (e) {
            console.warn('[Channels] WebSocket initialization failed. Starting polling fallback.', e);
            startPollingFallback();
        }
    }

    function fetchUnreadCount() {
        fetch('/api/notifications/unread-count/', {
            headers: { 'Accept': 'application/json' },
            credentials: 'same-origin'
        })
        .then(res => res.json())
        .then(data => {
            if (typeof data.unread_count !== 'undefined') {
                updateBadge(data.unread_count);
            }
        })
        .catch(() => {});
    }

    function startPollingFallback() {
        if (!pollingInterval) {
            fetchUnreadCount();
            pollingInterval = setInterval(fetchUnreadCount, 30000);
        }
    }

    // Expose helpers globally for inline actions
    window.markNotificationRead = function (id, btn) {
        fetch(`/api/notifications/${id}/read/`, {
            method: 'POST',
            headers: {
                'X-CSRFToken': getCsrfToken(),
                'Content-Type': 'application/json',
                'Accept': 'application/json'
            },
            credentials: 'same-origin'
        })
        .then(res => res.json())
        .then(data => {
            updateBadge(data.unread_count);
            const row = document.getElementById(`notification-row-${id}`);
            if (row) {
                row.classList.remove('notification-unread');
                row.classList.add('notification-read');
                if (btn) btn.remove();
            }
        })
        .catch(err => console.error('Failed to mark notification read:', err));
    };

    window.markAllNotificationsRead = function () {
        fetch('/api/notifications/read-all/', {
            method: 'POST',
            headers: {
                'X-CSRFToken': getCsrfToken(),
                'Content-Type': 'application/json',
                'Accept': 'application/json'
            },
            credentials: 'same-origin'
        })
        .then(res => res.json())
        .then(data => {
            updateBadge(0);
            document.querySelectorAll('.notification-unread').forEach(el => {
                el.classList.remove('notification-unread');
                el.classList.add('notification-read');
            });
            document.querySelectorAll('.btn-mark-single-read').forEach(btn => btn.remove());
        })
        .catch(err => console.error('Failed to mark all notifications read:', err));
    };

    // Initialize on page load
    document.addEventListener('DOMContentLoaded', function () {
        initWebSocket();
    });
})();
