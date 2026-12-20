"""Контекст-процессоры: данные, доступные во всех шаблонах."""

from .notifications import unread_count


def notification_context(request):
    """Счётчик непрочитанных уведомлений для колокольчика в навигации."""
    user = getattr(request, 'user', None)
    return {'unread_notifications': unread_count(user)}
