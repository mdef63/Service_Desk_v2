"""Импорт заявок из почтового ящика (email-to-ticket).

Читает непрочитанные письма по IMAP и создаёт из них тикеты:
тема письма — заголовок, текст — описание, отправитель — email.

Настройка (переменные окружения или аргументы команды):
    EMAIL_IMAP_HOST, EMAIL_IMAP_USER, EMAIL_IMAP_PASSWORD

Запуск::

    python manage.py import_emails
    python manage.py import_emails --host imap.example.com --limit 10 --folder INBOX
"""

import email
import imaplib
import re

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from engine import telegram
from engine.models import Ticket
from engine.priority import suggest_priority


class Command(BaseCommand):
    help = 'Создаёт тикеты из непрочитанных писем по IMAP.'

    def add_arguments(self, parser):
        parser.add_argument('--host', default=settings.EMAIL_IMAP_HOST,
                            help='Хост IMAP-сервера')
        parser.add_argument('--user', default=settings.EMAIL_IMAP_USER,
                            help='Логин ящика')
        parser.add_argument('--password', default=settings.EMAIL_IMAP_PASSWORD,
                            help='Пароль ящика')
        parser.add_argument('--folder', default='INBOX',
                            help='Имя папки с письмами')
        parser.add_argument('--limit', type=int, default=20,
                            help='Максимум писем за запуск')
        parser.add_argument('--mark-read', action='store_true', default=True,
                            help='Помечать обработанные письма прочитанными')

    def handle(self, *args, **options):
        host = options['host']
        if not host or not options['user'] or not options['password']:
            raise CommandError(
                'Не заданы параметры IMAP. Укажите EMAIL_IMAP_HOST / '
                'EMAIL_IMAP_USER / EMAIL_IMAP_PASSWORD в окружении или '
                'аргументы --host/--user/--password.')

        try:
            connection = imaplib.IMAP4_SSL(host)
            connection.login(options['user'], options['password'])
            connection.select(options['folder'])
        except Exception as exc:  # noqa: BLE001 — сеть может отказать по-разному
            raise CommandError(f'Не удалось подключиться к {host}: {exc}') from exc

        created = 0
        try:
            status, data = connection.search(None, 'UNSEEN')
            if status != 'OK':
                raise CommandError('Сервер не вернул список писем.')

            for num in data[0].split()[:options['limit']]:
                status, msg_data = connection.fetch(num, '(RFC822)')
                if status != 'OK' or not msg_data or msg_data[0] is None:
                    continue
                message = email.message_from_bytes(msg_data[0][1])
                ticket = self.create_ticket(message)
                if ticket:
                    created += 1
                    self.stdout.write(f'Создан тикет #{ticket.id}: {ticket.title}')
                if options['mark_read']:
                    connection.store(num, '+FLAGS', '\\Seen')
        finally:
            try:
                connection.logout()
            except Exception:  # noqa: BLE001
                pass

        self.stdout.write(self.style.SUCCESS(
            f'Готово: создано тикетов — {created}.'))

    def create_ticket(self, message):
        title = (message.get('Subject') or '').strip() or 'Заявка из почты'
        body = self.extract_body(message)
        sender = message.get('From') or ''
        sender_email = ''
        match = re.search(r'[\w\-.]+@[\w\-.]+', sender)
        if match:
            sender_email = match.group(0)

        if Ticket.objects.filter(title=title[:150],
                                 email_address=sender_email or None).exists():
            # Такое письмо уже обрабатывалось ранее.
            return None

        # Приоритет определяем автоматически по теме и тексту письма.
        priority, _matched = suggest_priority(f'{title} {body}')

        ticket = Ticket.objects.create(
            title=title[:150],
            description=body[:15000],
            email_address=sender_email or None,
            priority=priority,
            priority_auto=True,
        )
        # Уведомление в Telegram-чат поддержки (если настроен).
        telegram.notify_new_ticket(ticket)
        return ticket

    @staticmethod
    def extract_body(message):
        """Достаёт текст письма: text/plain, иначе — урезанный text/html."""
        if message.is_multipart():
            for part in message.walk():
                if part.get_content_type() == 'text/plain':
                    payload = part.get_payload(decode=True)
                    charset = part.get_content_charset() or 'utf-8'
                    return payload.decode(charset, errors='replace').strip()
            for part in message.walk():
                if part.get_content_type() == 'text/html':
                    payload = part.get_payload(decode=True)
                    charset = part.get_content_charset() or 'utf-8'
                    html = payload.decode(charset, errors='replace')
                    return re.sub(r'<[^>]+>', '', html).strip()
            return ''
        payload = message.get_payload(decode=True)
        if payload is None:
            return ''
        charset = message.get_content_charset() or 'utf-8'
        return payload.decode(charset, errors='replace').strip()
