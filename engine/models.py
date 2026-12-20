import datetime

from autoslug import AutoSlugField
from django.conf import settings
from django.contrib.auth.models import User
from django.db import models
from django.shortcuts import reverse
from django.utils import timezone
from django.utils.text import slugify as django_slugify
from django.utils.translation import gettext_lazy as _
from simple_history.models import HistoricalRecords


def slugify(value):
    """
    Slugify с сохранением кириллицы: стандартная версия Django
    полностью вырезает такие символы, из-за чего слаг русского
    заголовка получался пустым.
    """
    return django_slugify(value, allow_unicode=True)


PRIORITY_CHOICES = (
    (1, _('1. Критический')),
    (2, _('2. Высокий')),
    (3, _('3. Нормальный')),
    (4, _('4. Низкий')),
    (5, _('5. Очень низкий')),
)

STATUS_CHOICES = (
    ('Open', _('Открытый')),
    ('Resolved', _('На рассмотрении')),
    ('Closed', _('Закрытый')),
)


class Category(models.Model):
    """Категория тикета: «Оборудование», «Софт», «Сеть» и т.п."""

    name = models.CharField(max_length=100, unique=True, verbose_name=_('Название'))
    description = models.TextField(blank=True, verbose_name=_('Описание'))

    class Meta:
        verbose_name = _('Категория')
        verbose_name_plural = _('Категории')
        ordering = ['name']

    def __str__(self):
        return self.name


class Ticket(models.Model):
    title = models.CharField(
        max_length=150,
        help_text='Заголовок'
    )

    created = models.DateTimeField(
        auto_now_add=True
    )

    modified = models.DateTimeField(
        blank=True,
        null=True,
        help_text='Дата последнего обновления'
    )

    # Слаг генерируется из заголовка. unique=True гарантирует
    # уникальность: при совпадении добавляется "-2", "-3" и т.д.
    slug = AutoSlugField(
        populate_from='title',
        slugify=slugify,
        unique=True,
    )

    description = models.CharField(
        max_length=15000,
        help_text='Описание проблемы'
    )

    resolution = models.CharField(
        max_length=15000,
        blank=True,
        help_text='Решение проблемы'
    )

    priority = models.IntegerField(_('Priority'), choices=PRIORITY_CHOICES,
                                   default=3,
                                   blank=True,
                                   help_text=_('Приоритет'),
                                   )

    priority_auto = models.BooleanField(
        default=False,
        verbose_name=_('Приоритет определён автоматически'),
        help_text='Приоритет вычислен по тексту заявки, а не выбран вручную',
    )

    email_address = models.EmailField(
        blank=True,
        null=True,
        help_text='Email'
    )

    status = models.CharField(_('Status'), choices=STATUS_CHOICES,
                              default='Open',
                              blank=True,
                              max_length=20,
                              help_text='Статус'
                              )

    created_by = models.ForeignKey(
        User,
        verbose_name=_('Автор'),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_tickets',
    )

    assigned_to = models.ForeignKey(
        User,
        verbose_name=_('Исполнитель'),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='assigned_tickets',
        help_text='Сотрудник поддержки, отвечающий за тикет',
    )

    category = models.ForeignKey(
        Category,
        verbose_name=_('Категория'),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='tickets',
    )

    # Аудит всех изменений полей тикета (django-simple-history).
    history = HistoricalRecords()

    def get_absolute_url(self):
        return reverse('ticket_detail_url', kwargs={'slug': self.slug})

    def get_update_url(self):
        return reverse('ticket_update_url', kwargs={'slug': self.slug})

    def get_resolute_url(self):
        return reverse('ticket_resolute_url', kwargs={'slug': self.slug})

    def get_delete_url(self):
        return reverse('ticket_delete_url', kwargs={'slug': self.slug})

    @property
    def sla_hours(self):
        """Норматив времени на решение по приоритету (из settings)."""
        return settings.SLA_HOURS_BY_PRIORITY.get(self.priority)

    @property
    def deadline(self):
        """Дедлайн решения: создание + SLA-норматив."""
        if self.sla_hours is None:
            return None
        return self.created + datetime.timedelta(hours=self.sla_hours)

    @property
    def is_overdue(self):
        """Просрочен ли SLA (для нерешённых тикетов)."""
        if self.status == 'Closed' or self.deadline is None:
            return False
        return timezone.now() > self.deadline

    def __str__(self):
        return f'{self.title}'

    class Meta:
        ordering = ['-created']
        indexes = [
            models.Index(fields=['status', '-created']),
            models.Index(fields=['priority']),
        ]


class UpdatedTicket(models.Model):
    """Комментарий/промежуточный ответ по тикету."""

    ticket = models.ForeignKey(
        Ticket,
        on_delete=models.CASCADE,
        verbose_name=_('UpdatedTicket'),
        related_name='comments',
    )

    date = models.DateTimeField(
        auto_now_add=True,
        null=True
    )

    Resolve = models.CharField(
        max_length=1500,
        verbose_name=_('Текст комментария'),
    )

    author = models.ForeignKey(
        User,
        verbose_name=_('Автор'),
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='comments',
    )

    class Meta:
        ordering = ['date']
        verbose_name = _('Комментарий')
        verbose_name_plural = _('Комментарии')


class Attachment(models.Model):
    """Файл, прикреплённый к тикету (скриншот и т.п.)."""

    ticket = models.ForeignKey(
        Ticket,
        on_delete=models.CASCADE,
        related_name='attachments',
        verbose_name=_('Тикет'),
    )

    file = models.FileField(upload_to='attachments/%Y/%m', verbose_name=_('Файл'))

    uploaded_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='uploaded_attachments',
    )

    uploaded = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-uploaded']
        verbose_name = _('Вложение')
        verbose_name_plural = _('Вложения')

    def __str__(self):
        return self.file.name


class TotpCredential(models.Model):
    """Секрет TOTP для двухфакторной аутентификации (2FA)."""

    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name='totp_credential',
    )

    secret = models.CharField(max_length=32)

    created = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'2FA для {self.user.username}'


class KnowledgeArticle(models.Model):
    """Статья базы знаний: типовая проблема и её решение."""

    title = models.CharField(max_length=200, verbose_name=_('Заголовок'))

    slug = AutoSlugField(
        populate_from='title',
        slugify=slugify,
        unique=True,
    )

    summary = models.CharField(
        max_length=300,
        blank=True,
        verbose_name=_('Краткое описание'),
        help_text='Одно предложение для списка статей',
    )

    content = models.TextField(verbose_name=_('Решение'))

    keywords = models.CharField(
        max_length=500,
        blank=True,
        verbose_name=_('Ключевые слова'),
        help_text='Слова через запятую, по ним ищутся подходящие статьи',
    )

    category = models.ForeignKey(
        Category,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='articles',
        verbose_name=_('Категория'),
    )

    author = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='articles',
        verbose_name=_('Автор'),
    )

    published = models.BooleanField(default=True, verbose_name=_('Опубликовано'))

    views = models.PositiveIntegerField(default=0, verbose_name=_('Просмотров'))

    useful_count = models.PositiveIntegerField(
        default=0, verbose_name=_('Отметок «полезно»'))

    created = models.DateTimeField(auto_now_add=True)
    modified = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = _('Статья базы знаний')
        verbose_name_plural = _('База знаний')
        ordering = ['category__name', 'title']

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse('kb_article_detail_url', kwargs={'slug': self.slug})

    def keyword_list(self):
        """Ключевые слова списком (для поиска совпадений)."""
        return [w.strip().lower() for w in self.keywords.split(',') if w.strip()]


class CannedResponse(models.Model):
    """Заготовка типового ответа для поддержки."""

    title = models.CharField(max_length=150, verbose_name=_('Название'))

    text = models.TextField(verbose_name=_('Текст'))

    used_count = models.PositiveIntegerField(default=0, verbose_name=_('Использований'))

    class Meta:
        verbose_name = _('Заготовка ответа')
        verbose_name_plural = _('Заготовки ответов')
        ordering = ['title']

    def __str__(self):
        return self.title


class Notification(models.Model):
    """Уведомление пользователя в интерфейсе сервиса."""

    KIND_CHOICES = (
        ('assigned', _('Назначение исполнителем')),
        ('comment', _('Новый комментарий')),
        ('resolved', _('Тикет решён')),
        ('overdue', _('Просрочен SLA')),
    )

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='notifications',
        verbose_name=_('Получатель'),
    )

    kind = models.CharField(
        max_length=20, choices=KIND_CHOICES, verbose_name=_('Тип'))

    ticket = models.ForeignKey(
        Ticket,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='notifications',
        verbose_name=_('Тикет'),
    )

    text = models.CharField(max_length=300, verbose_name=_('Текст'))

    is_read = models.BooleanField(default=False, verbose_name=_('Прочитано'))

    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _('Уведомление')
        verbose_name_plural = _('Уведомления')
        ordering = ['-created']
        indexes = [
            models.Index(fields=['user', 'is_read']),
        ]

    def __str__(self):
        return f'{self.kind} → {self.user.username}'


class TicketRating(models.Model):
    """Оценка качества поддержки пользователем после решения тикета."""

    STARS_CHOICES = [(i, str(i)) for i in range(1, 6)]

    ticket = models.ForeignKey(
        Ticket,
        on_delete=models.CASCADE,
        related_name='ratings',
        verbose_name=_('Тикет'),
    )

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='ticket_ratings',
        verbose_name=_('Автор оценки'),
    )

    stars = models.PositiveSmallIntegerField(
        choices=STARS_CHOICES, default=5, verbose_name=_('Оценка'))

    comment = models.TextField(
        blank=True, verbose_name=_('Комментарий'),
        help_text='Необязательно: что понравилось или не понравилось')

    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = _('Оценка тикета')
        verbose_name_plural = _('Оценки тикетов')
        ordering = ['-created']
        constraints = [
            models.UniqueConstraint(
                fields=['ticket', 'user'],
                name='unique_rating_per_user_per_ticket',
            ),
        ]

    def __str__(self):
        return f'{self.stars}★ для тикета #{self.ticket_id}'


class UserSettings(models.Model):
    """Настройки пользователя: telegram-уведомления."""

    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name='settings',
        verbose_name=_('Пользователь'),
    )

    telegram_chat_id = models.CharField(
        max_length=64,
        blank=True,
        verbose_name=_('Telegram chat ID'),
        help_text='Необязательно: идентификатор чата для личных уведомлений '
                  'о статусе ваших заявок',
    )

    class Meta:
        verbose_name = _('Настройки пользователя')
        verbose_name_plural = _('Настройки пользователей')

    def __str__(self):
        return f'Настройки {self.user.username}'
