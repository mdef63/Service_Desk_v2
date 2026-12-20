"""Контекст-процессоры: данные, доступные во всех шаблонах."""

from .notifications import unread_count


def _is_support(user):
    """Дубликат engine.views.is_support без импорта views во избежание
    циклических зависимостей при загрузке процессоров."""
    return (user.is_authenticated
            and (user.is_superuser or user.is_staff
                 or user.groups.filter(name='Support').exists()))


def notification_context(request):
    """Счётчик непрочитанных уведомлений и флаг поддержки для навигации."""
    user = getattr(request, 'user', None)
    return {
        'unread_notifications': unread_count(user),
        'is_support': _is_support(user),
    }
