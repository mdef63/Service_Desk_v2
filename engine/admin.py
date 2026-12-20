from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import Group, User
from django.db.models import Count
from django.utils import timezone
from django.utils.html import format_html
from simple_history.admin import SimpleHistoryAdmin

from .models import (
    Attachment,
    CannedResponse,
    Category,
    KnowledgeArticle,
    Notification,
    Ticket,
    TicketRating,
    TotpCredential,
    UpdatedTicket,
    UserSettings,
)
from .stats import get_dashboard_stats

# ---------------------------------------------------------------------------
# Собственный сайт админки: брендинг + дашборд на главной странице
# ---------------------------------------------------------------------------

class ServiceDeskAdminSite(admin.AdminSite):
    site_header = 'Service Desk'
    site_title = 'Service Desk'
    index_title = 'Администрирование'
    index_template = 'admin/service_desk_index.html'

    def each_context(self, request):
        # Дашборд показываем на всех страницах админки (данные небольшие).
        context = super().each_context(request)
        context['dashboard'] = get_dashboard_stats()
        return context


admin_site = ServiceDeskAdminSite(name='admin')


# ---------------------------------------------------------------------------
# Фильтры
# ---------------------------------------------------------------------------

class OverdueSLAFilter(admin.SimpleListFilter):
    """Фильтр по сроку SLA: дедлайн зависит от приоритета, поэтому
    считаем в Python, а не одним SQL-условием."""

    title = 'Просрочен SLA'
    parameter_name = 'sla'

    def lookups(self, request, model_admin):
        return (
            ('overdue', 'Просроченные'),
            ('ok', 'В сроке'),
        )

    def queryset(self, request, queryset):
        if self.value() == 'overdue':
            ids = [t.pk for t in queryset if t.is_overdue]
            return queryset.filter(pk__in=ids)
        if self.value() == 'ok':
            ids = [t.pk for t in queryset if not t.is_overdue]
            return queryset.filter(pk__in=ids)
        return queryset


class AssignedFilter(admin.SimpleListFilter):
    title = 'Назначение'
    parameter_name = 'assigned'

    def lookups(self, request, model_admin):
        return (
            ('assigned', 'Назначен исполнитель'),
            ('unassigned', 'Без исполнителя'),
        )

    def queryset(self, request, queryset):
        if self.value() == 'assigned':
            return queryset.filter(assigned_to__isnull=False)
        if self.value() == 'unassigned':
            return queryset.filter(assigned_to__isnull=True)
        return queryset


# ---------------------------------------------------------------------------
# Массовые действия
# ---------------------------------------------------------------------------

@admin.action(description='Закрыть выбранные тикеты')
def close_selected(modeladmin, request, queryset):
    updated = queryset.update(status='Closed', modified=timezone.now())
    modeladmin.message_user(request, f'Закрыто тикетов: {updated}.')


@admin.action(description='Вернуть выбранные тикеты в «Открытые»')
def reopen_selected(modeladmin, request, queryset):
    updated = queryset.update(status='Open', modified=timezone.now())
    modeladmin.message_user(request, f'Открыто тикетов: {updated}.')


@admin.action(description='Назначить исполнителем себя')
def assign_to_me(modeladmin, request, queryset):
    updated = queryset.update(assigned_to=request.user,
                              modified=timezone.now())
    modeladmin.message_user(
        request, f'Исполнитель назначен ({updated} шт.).')


@admin.action(description='Снять исполнителя')
def unassign_selected(modeladmin, request, queryset):
    updated = queryset.update(assigned_to=None, modified=timezone.now())
    modeladmin.message_user(request, f'Исполнитель снят ({updated} шт.).')


# ---------------------------------------------------------------------------
# Инлайны
# ---------------------------------------------------------------------------

class CommentInline(admin.TabularInline):
    model = UpdatedTicket
    extra = 0
    fields = ('author', 'date', 'Resolve')
    readonly_fields = ('date',)
    autocomplete_fields = ('author',)


class AttachmentInline(admin.TabularInline):
    model = Attachment
    extra = 0
    readonly_fields = ('uploaded',)


# ---------------------------------------------------------------------------
# Тикеты
# ---------------------------------------------------------------------------

class TicketAdmin(SimpleHistoryAdmin):
    list_display = ('id', 'title', 'status', 'priority', 'category',
                    'assigned_to', 'sla_display', 'created', 'modified')
    list_display_links = ('title',)
    list_filter = (OverdueSLAFilter, AssignedFilter, 'status', 'priority',
                   'category', 'created_by')
    search_fields = ('title', 'description', 'resolution')
    date_hierarchy = 'created'
    autocomplete_fields = ('created_by', 'assigned_to')
    inlines = [CommentInline, AttachmentInline]
    readonly_fields = ('created', 'slug')
    list_select_related = ('category', 'created_by', 'assigned_to')
    list_per_page = 25
    save_on_top = True
    actions = [close_selected, reopen_selected, assign_to_me,
               unassign_selected]

    fieldsets = (
        ('Заявка', {
            'fields': ('title', 'slug', 'description', 'category'),
        }),
        ('Классификация и ответственные', {
            'fields': ('status', 'priority', 'created_by', 'assigned_to'),
        }),
        ('Контакт', {
            'fields': ('email_address',),
            'classes': ('collapse',),
        }),
        ('Решение', {
            'fields': ('resolution',),
        }),
        ('Даты', {
            'fields': ('created', 'modified'),
            'classes': ('collapse',),
        }),
    )

    @admin.display(description='SLA-дедлайн')
    def sla_display(self, obj):
        if obj.status == 'Closed':
            return '—'
        if obj.deadline is None:
            return '—'
        if obj.is_overdue:
            return format_html(
                '<strong style="color:#dc3545;">Просрочен ({})</strong>',
                obj.deadline.strftime('%d.%m %H:%M'))
        return obj.deadline.strftime('%d.%m %H:%M')


# ---------------------------------------------------------------------------
# Пользователи и группы
# ---------------------------------------------------------------------------

class ServiceDeskUserAdmin(UserAdmin):
    search_fields = ('username', 'first_name', 'last_name', 'email')
    list_display = ('username', 'email', 'first_name', 'last_name',
                    'is_staff', 'is_active', 'created_count', 'assigned_count')
    ordering = ('username',)
    list_per_page = 25

    def get_queryset(self, request):
        return (super().get_queryset(request)
                .annotate(created_count=Count('created_tickets'),
                          assigned_count=Count('assigned_tickets')))

    @admin.display(description='Создал тикетов')
    def created_count(self, obj):
        return obj.created_count

    @admin.display(description='В работе')
    def assigned_count(self, obj):
        return obj.assigned_count


class GroupAdmin(admin.ModelAdmin):
    list_display = ('name', 'users_count')
    search_fields = ('name',)

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(users_count=Count('user'))

    @admin.display(description='Пользователей')
    def users_count(self, obj):
        return obj.users_count


# ---------------------------------------------------------------------------
# Остальные модели
# ---------------------------------------------------------------------------

class CategoryAdmin(admin.ModelAdmin):
    list_display = ('name', 'description', 'tickets_count')
    search_fields = ('name',)

    def get_queryset(self, request):
        return (super().get_queryset(request)
                .annotate(tickets_count=Count('tickets')))

    @admin.display(description='Тикетов')
    def tickets_count(self, obj):
        return obj.tickets_count


class UpdatedTicketAdmin(admin.ModelAdmin):
    list_display = ('ticket', 'author', 'date')
    list_select_related = ('ticket', 'author')
    list_filter = ('date',)
    search_fields = ('Resolve', 'ticket__title')
    autocomplete_fields = ('ticket', 'author')
    date_hierarchy = 'date'
    list_per_page = 25


class AttachmentAdmin(admin.ModelAdmin):
    list_display = ('file_link', 'ticket', 'uploaded_by', 'uploaded')
    list_select_related = ('ticket', 'uploaded_by')
    readonly_fields = ('uploaded',)
    autocomplete_fields = ('ticket',)
    list_per_page = 25

    @admin.display(description='Файл')
    def file_link(self, obj):
        return format_html('<a href="{}" target="_blank">{}</a>',
                           obj.file.url, obj.file.name)


class KnowledgeArticleAdmin(admin.ModelAdmin):
    list_display = ('title', 'category', 'published', 'views', 'useful_count',
                    'modified')
    list_filter = ('category', 'published')
    search_fields = ('title', 'summary', 'content', 'keywords')
    prepopulated_fields = {'slug': ('title',)}
    readonly_fields = ('views', 'useful_count', 'created', 'modified')
    date_hierarchy = 'created'
    list_per_page = 25


class CannedResponseAdmin(admin.ModelAdmin):
    list_display = ('title', 'used_count')
    search_fields = ('title', 'text')


class TotpCredentialAdmin(admin.ModelAdmin):
    list_display = ('user', 'created')
    search_fields = ('user__username',)

    def has_add_permission(self, request):
        # Секреты создаются только через страницу настройки 2FA.
        return False


class NotificationAdmin(admin.ModelAdmin):
    list_display = ('user', 'kind', 'ticket', 'is_read', 'created')
    list_filter = ('kind', 'is_read')
    search_fields = ('user__username', 'text')
    readonly_fields = ('created',)
    date_hierarchy = 'created'

    def has_add_permission(self, request):
        # Уведомления создаются только автоматически.
        return False


class TicketRatingAdmin(admin.ModelAdmin):
    list_display = ('ticket', 'user', 'stars', 'created')
    list_filter = ('stars',)
    search_fields = ('ticket__title', 'user__username', 'comment')
    readonly_fields = ('created',)
    date_hierarchy = 'created'

    def has_add_permission(self, request):
        # Оценки ставятся только пользователями на странице тикета.
        return False


class UserSettingsAdmin(admin.ModelAdmin):
    list_display = ('user', 'telegram_chat_id')
    search_fields = ('user__username',)


# ---------------------------------------------------------------------------
# Регистрация в сайте админки
# ---------------------------------------------------------------------------

admin_site.register(Ticket, TicketAdmin)
admin_site.register(Category, CategoryAdmin)
admin_site.register(UpdatedTicket, UpdatedTicketAdmin)
admin_site.register(Attachment, AttachmentAdmin)
admin_site.register(KnowledgeArticle, KnowledgeArticleAdmin)
admin_site.register(CannedResponse, CannedResponseAdmin)
admin_site.register(TotpCredential, TotpCredentialAdmin)
admin_site.register(Notification, NotificationAdmin)
admin_site.register(TicketRating, TicketRatingAdmin)
admin_site.register(UserSettings, UserSettingsAdmin)
admin_site.register(User, ServiceDeskUserAdmin)
admin_site.register(Group, GroupAdmin)
