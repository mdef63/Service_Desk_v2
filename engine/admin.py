from django.contrib import admin

from .models import Ticket, UpdatedTicket


class UpdatedTicketInline(admin.TabularInline):
    model = UpdatedTicket
    extra = 0


@admin.register(Ticket)
class TicketAdmin(admin.ModelAdmin):
    list_display = ('id', 'title', 'status', 'priority', 'created', 'modified')
    list_filter = ('status', 'priority')
    search_fields = ('title', 'description')
    inlines = [UpdatedTicketInline]
