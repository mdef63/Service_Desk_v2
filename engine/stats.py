"""Общая статистика тикетов.

Используется и публичной страницей /ticket-stats/, и дашбордом админки.
"""

import datetime

from django.utils import timezone

from .models import Ticket


def get_dashboard_stats():
    """Сводка по тикетам для дашборда и страницы статистики."""
    all_tickets = Ticket.objects.all()
    closed_tickets = all_tickets.filter(status='Closed')

    # Среднее время решения — только по закрытым с датой изменения.
    resolved_tickets = [t for t in closed_tickets if t.modified is not None]
    if resolved_tickets:
        total_seconds = sum(
            (t.modified - t.created).total_seconds() for t in resolved_tickets
        )
        avg_hours = total_seconds / len(resolved_tickets) / (60 * 60)
    else:
        avg_hours = 0

    week_ago = timezone.now() - datetime.timedelta(days=7)

    return {
        'total': all_tickets.count(),
        'open': all_tickets.filter(status='Open').count(),
        'resolved': all_tickets.filter(status='Resolved').count(),
        'closed': closed_tickets.count(),
        'overdue': sum(1 for t in all_tickets if t.is_overdue),
        'unassigned': all_tickets.filter(
            assigned_to__isnull=True,
            status__in=['Open', 'Resolved'],
        ).count(),
        'new_this_week': all_tickets.filter(created__gte=week_ago).count(),
        'avg_resolution_hours': avg_hours,
    }
