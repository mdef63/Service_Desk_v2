"""SLA-дайджест для поддержки.

Собирает просроченные тикеты и тикеты без исполнителя и отправляет
сводку сотрудникам поддержки по email. Подходит для запуска по cron::

    python manage.py send_sla_digest
"""

from django.conf import settings
from django.contrib.auth.models import User
from django.core.mail import send_mail
from django.core.management.base import BaseCommand
from django.db.models import Q
from django.utils import timezone

from engine.models import Ticket


def support_users():
    """Все сотрудники поддержки: staff, суперюзеры и группа Support."""
    return (User.objects.filter(Q(is_staff=True) | Q(groups__name='Support'))
            | User.objects.filter(is_superuser=True)).distinct()


class Command(BaseCommand):
    help = ('Отправляет сотрудникам поддержки сводку по просроченным '
            'SLA тикетам и тикетам без исполнителя.')

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true',
                            help='Только напечатать сводку, без отправки')

    def handle(self, *args, **options):
        now = timezone.now()
        active = (Ticket.objects.exclude(status='Closed')
                  .select_related('assigned_to', 'created_by'))

        overdue_tickets = []
        unassigned = []
        for ticket in active:
            deadline = ticket.deadline
            if deadline is not None and deadline < now:
                overdue_tickets.append(ticket)
            if ticket.assigned_to_id is None:
                unassigned.append(ticket)

        overdue_tickets.sort(key=lambda t: t.deadline)

        lines = [
            f'Просрочен SLA: {len(overdue_tickets)}',
            f'Без исполнителя: {len(unassigned)}',
            '',
        ]
        if overdue_tickets:
            lines.append('=== Просрочены ===')
            for t in overdue_tickets[:20]:
                lines.append(
                    f'  #{t.id} [{t.get_priority_display()}] {t.title} '
                    f'— дедлайн {t.deadline:%d.%m.%Y %H:%M}')
        if unassigned:
            lines.append('=== Без исполнителя ===')
            for t in unassigned[:20]:
                lines.append(f'  #{t.id} [{t.get_priority_display()}] {t.title}')

        summary = '\n'.join(lines)

        if options['dry_run']:
            self.stdout.write(summary)
            return

        recipients = [u.email for u in support_users() if u.email]
        if not recipients:
            self.stdout.write(self.style.WARNING(
                'Нет сотрудников поддержки с указанным email — '
                'письмо не отправлено.'))
            return

        send_mail(
            subject=(f'SLA-дайджест: просрочено {len(overdue_tickets)}, '
                     f'без исполнителя {len(unassigned)}'),
            message=summary,
            from_email=settings.DEFAULT_FROM_EMAIL,
            recipient_list=recipients,
            fail_silently=True,
        )
        self.stdout.write(self.style.SUCCESS(
            f'SLA-дайджест отправлен: {len(recipients)} получатель(ей).'))
