"""Telegram-уведомления через Bot API (без внешних зависимостей).

Если TELEGRAM_BOT_TOKEN не задан в настройках — модуль молча отключён.
Высокоуровневые функции (notify_new_ticket и т.п.) принимают объект
тикета и сами формируют текст сообщения.
"""

import html
import json
import logging
import urllib.parse
from urllib.request import urlopen

from django.conf import settings

logger = logging.getLogger(__name__)

API_URL = 'https://api.telegram.org/bot{token}/{method}'
REQUEST_TIMEOUT = 10


def is_enabled():
    """Включены ли телеграм-уведомления (задан ли токен)."""
    return bool(getattr(settings, 'TELEGRAM_BOT_TOKEN', ''))


def send_message(text, chat_id=None):
    """Отправить сообщение. Без chat_id — в чат поддержки.

    Возвращает True при успехе. Любые сетевые ошибки гасятся и
    логируются: уведомления не должны ронять основной поток.
    """
    token = getattr(settings, 'TELEGRAM_BOT_TOKEN', '')
    chat_id = chat_id or getattr(settings, 'TELEGRAM_SUPPORT_CHAT_ID', '')
    if not token or not chat_id:
        return False

    url = API_URL.format(token=token, method='sendMessage')
    data = {'chat_id': str(chat_id), 'text': text, 'parse_mode': 'HTML'}
    body = urllib.parse.urlencode(data).encode()
    try:
        with urlopen(url, data=body, timeout=REQUEST_TIMEOUT) as response:
            payload = json.loads(response.read().decode())
        return bool(payload.get('ok'))
    except Exception:  # noqa: BLE001
        logger.warning('Не удалось отправить сообщение в Telegram',
                       exc_info=True)
        return False


# ---------------------------------------------------------------------------
# Высокоуровневые уведомления
# ---------------------------------------------------------------------------

def _ticket_link(ticket):
    """Ссылка на тикет (абсолютная, если BASE_URL задан)."""
    base = getattr(settings, 'SITE_BASE_URL', '').rstrip('/')
    path = ticket.get_absolute_url()
    return f'{base}{path}' if base else path


def notify_new_ticket(ticket):
    """Новая заявка — в чат поддержки."""
    if not is_enabled():
        return False
    author = (ticket.created_by.username
              if ticket.created_by_id else 'аноним')
    text = (
        f'🆕 Новая заявка #{ticket.id}: <b>{html.escape(ticket.title)}</b>\n'
        f'Приоритет: {html.escape(ticket.get_priority_display())}\n'
        f'Автор: {html.escape(author)}\n'
        f'{html.escape(_ticket_link(ticket))}'
    )
    return send_message(text)


def notify_ticket_assigned(ticket):
    """Заявку взяли в работу — автору (если указан его chat ID)."""
    if not is_enabled() or not ticket.created_by_id:
        return False
    settings_obj = getattr(ticket.created_by, 'settings', None)
    chat_id = getattr(settings_obj, 'telegram_chat_id', '') if settings_obj else ''
    if not chat_id:
        return False
    text = (
        f'👷 Заявка #{ticket.id} «{html.escape(ticket.title)}» '
        f'взята в работу: {html.escape(ticket.assigned_to.username)}'
    )
    return send_message(text, chat_id=chat_id)


def notify_ticket_resolved(ticket):
    """Заявка решена — автору (если указан его chat ID)."""
    if not is_enabled() or not ticket.created_by_id:
        return False
    settings_obj = getattr(ticket.created_by, 'settings', None)
    chat_id = getattr(settings_obj, 'telegram_chat_id', '') if settings_obj else ''
    if not chat_id:
        return False
    text = (
        f'✅ Заявка #{ticket.id} «{html.escape(ticket.title)}» решена. '
        f'Оцените работу поддержки на странице тикета.'
    )
    return send_message(text, chat_id=chat_id)
