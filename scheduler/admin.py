from django.contrib import admin
from .models import ScheduledMessage


@admin.register(ScheduledMessage)
class ScheduledMessageAdmin(admin.ModelAdmin):
    list_display = ['sender', 'receiver', 'group', 'scheduled_time', 'is_sent']
    list_filter = ['is_sent']
    search_fields = ['sender__email', 'receiver__email']
