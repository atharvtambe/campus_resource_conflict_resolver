from django import forms
from .models import NotificationPreference


class NotificationPreferenceForm(forms.ModelForm):
    class Meta:
        model = NotificationPreference
        fields = ['in_app_enabled', 'email_enabled', 'reminder_enabled', 'maintenance_enabled']
        labels = {
            'in_app_enabled': 'Real-Time In-App Alerts',
            'email_enabled': 'Transactional Email Notifications',
            'reminder_enabled': 'Booking Updates & Reminders',
            'maintenance_enabled': 'Maintenance & Conflict Alerts',
        }
        widgets = {
            'in_app_enabled': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'email_enabled': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'reminder_enabled': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'maintenance_enabled': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }
