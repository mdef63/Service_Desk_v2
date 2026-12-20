"""Создание уведомлений в интерфейсе сервиса.

Отдельный модуль, чтобы вьюхи не дублировали логику: одно место —
один формат текста уведомления.
"""

from .models import Notification


def notify(user, kind, ticket, text):
    """Создать уведомление, если пользователь валиден."""
    if user is None:
        return None
    return Notification.objects.create(
        user=user, kind=kind, ticket=ticket, text=text)


def notify_users(users, kind, ticket, text, exclude=None):
    """Уведомить несколько пользователей, пропустив exclude."""
    for user in users:
        if user is None or (exclude is not None
                            and user.pk == exclude.pk):
            continue
        notify(user, kind, ticket, text)


def unread_count(user):
    """Количество непрочитанных уведомлений пользователя."""
    if not user or not user.is_authenticated:
        return 0
    return Notification.objects.filter(user=user, is_read=False).count()
