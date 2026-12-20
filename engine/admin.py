from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import Attachment, Category, Ticket, TotpCredential, UpdatedTicket


class CommentInline(admin.TabularInline):
    model = UpdatedTicket
    extra = 0
    fields = ('author', 'date', 'Resolve')
    readonly_fields = ('date',)


class AttachmentInline(admin.TabularInline):
    model = Attachment
    extra = 0
    readonly_fields = ('uploaded',)


@admin.register(Ticket)
class TicketAdmin(SimpleHistoryAdmin):
    list_display = ('id', 'title', 'status', 'priority', 'category',
                    'created_by', 'assigned_to', 'created', 'modified')
    list_filter = ('status', 'priority', 'category')
    search_fields = ('title', 'description')
    date_hierarchy = 'created'
    inlines = [CommentInline, AttachmentInline]
    readonly_fields = ('created',)


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'description')
    search_fields = ('name',)


@admin.register(UpdatedTicket)
class UpdatedTicketAdmin(admin.ModelAdmin):
    list_display = ('ticket', 'author', 'date')
    list_filter = ('author',)
    search_fields = ('Resolve',)


@admin.register(Attachment)
class AttachmentAdmin(admin.ModelAdmin):
    list_display = ('file', 'ticket', 'uploaded_by', 'uploaded')


@admin.register(TotpCredential)
class TotpCredentialAdmin(admin.ModelAdmin):
    list_display = ('user', 'created')

    def has_add_permission(self, request):
        # Секреты создаются только через страницу настройки 2FA.
        return False
