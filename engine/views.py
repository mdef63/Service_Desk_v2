import csv
import datetime
import io

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.models import User
from django.core.mail import send_mail
from django.core.paginator import Paginator
from django.db.models import Avg, Count, Q
from django.db.models.functions import TruncDate
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views import View
from django.views.generic import DeleteView

from . import telegram
from .forms import TicketForm, TicketForm2, UpdatedTicketForm
from .kb import find_related_articles
from .models import (
    PRIORITY_CHOICES,
    STATUS_CHOICES,
    CannedResponse,
    Category,
    KnowledgeArticle,
    Notification,
    Ticket,
    TicketRating,
    UserSettings,
)
from .notifications import notify
from .priority import suggest_priority

# ---------------------------------------------------------------------------
# Роли и доступ
# ---------------------------------------------------------------------------

def is_support(user):
    """Сотрудник поддержки: staff, суперюзер или член группы Support."""
    return (user.is_authenticated
            and (user.is_superuser or user.is_staff
                 or user.groups.filter(name='Support').exists()))


def can_edit_ticket(user, ticket):
    """Тикет может редактировать автор или поддержка."""
    return is_support(user) or (user.is_authenticated
                                and ticket.created_by_id == user.id)


SUPPORT_REQUIRED_MESSAGE = 'Это действие доступно только сотрудникам поддержки.'


class SupportRequiredMixin(LoginRequiredMixin):
    """Доступ только сотрудникам поддержки."""

    def dispatch(self, request, *args, **kwargs):
        if not is_support(request.user):
            messages.error(request, SUPPORT_REQUIRED_MESSAGE)
            return redirect('ticket_list_open_url')
        return super().dispatch(request, *args, **kwargs)


class TicketOwnerOrSupportRequiredMixin(LoginRequiredMixin):
    """Доступ автору тикета или поддержке."""

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        ticket = get_object_or_404(Ticket, slug=kwargs['slug'])
        if not can_edit_ticket(request.user, ticket):
            messages.error(request, 'Редактировать чужой тикет может только поддержка.')
            return redirect(ticket)
        return super().dispatch(request, *args, **kwargs)


# ---------------------------------------------------------------------------
# Общиеaux helpers
# ---------------------------------------------------------------------------

SORT_CHOICES = {
    '-created': 'Сначала новые',
    'created': 'Сначала старые',
    '-priority': 'Приоритет: от низкого к высокому',
    'priority': 'Приоритет: от высокого к низкому',
    'title': 'Заголовок (А→Я)',
    '-title': 'Заголовок (Я→А)',
    '-modified': 'По времени изменения',
}

STATUS_LABELS = dict(STATUS_CHOICES)


def apply_ticket_filters(request, queryset):
    """Поиск, фильтры и сортировка для списков тикетов.

    Возвращает (queryset, словарь для шаблона с параметрами фильтров).
    """
    search = request.GET.get('search', '').strip()
    if search:
        queryset = queryset.filter(
            Q(title__icontains=search) | Q(description__icontains=search)
        )

    priority = request.GET.get('priority', '')
    if priority.isdigit():
        queryset = queryset.filter(priority=int(priority))

    category = request.GET.get('category', '')
    if category:
        queryset = queryset.filter(category_id=category)

    assignee = request.GET.get('assignee', '')
    if assignee == 'none':
        queryset = queryset.filter(assigned_to__isnull=True)
    elif assignee:
        queryset = queryset.filter(assigned_to__username=assignee)

    sort = request.GET.get('sort', '')
    if sort not in SORT_CHOICES:
        sort = '-created'
    queryset = queryset.order_by(sort)

    filter_context = {
        'search': search,
        'priority': priority,
        'category': category,
        'assignee': assignee,
        'sort': sort,
        'sort_choices': SORT_CHOICES,
        'ticket_priorities': PRIORITY_CHOICES,
        'categories': Category.objects.all(),
        'support_users': User.objects.filter(
            is_staff=True) | User.objects.filter(groups__name='Support'),
    }
    return queryset, filter_context


def paginate(request, queryset, per_page=16):
    paginator = Paginator(queryset, per_page)
    page = paginator.get_page(request.GET.get('page', 1))

    # Строка запроса без номера страницы — для пагинатора и ссылок сортировки.
    query = request.GET.copy()
    query.pop('page', None)
    base_query = query.urlencode()

    return page, base_query


def notify_by_email(ticket, subject, body):
    """Письмо автору тикета, если указан email. Ошибки почты не роняют сайт."""
    if not ticket.email_address:
        return
    send_mail(
        subject,
        body,
        settings.DEFAULT_FROM_EMAIL,
        [ticket.email_address],
        fail_silently=True,
    )


def save_attachments(request, ticket):
    """Сохраняет файлы из request.FILES['attachments'] к тикету."""
    files = request.FILES.getlist('attachments')
    max_size = settings.ATTACHMENT_MAX_SIZE_MB * 1024 * 1024
    saved = 0
    for f in files:
        if f.size > max_size:
            messages.error(
                request,
                f'Файл «{f.name}» слишком большой '
                f'(максимум {settings.ATTACHMENT_MAX_SIZE_MB} МБ).')
            continue
        ticket.attachments.create(
            file=f,
            uploaded_by=request.user if request.user.is_authenticated else None,
        )
        saved += 1
    if saved:
        messages.success(request, f'Загружено файлов: {saved}.')
    return saved


# ---------------------------------------------------------------------------
# Списки тикетов
# ---------------------------------------------------------------------------

def ticket_list_open(request):
    tickets, filter_context = apply_ticket_filters(
        request, Ticket.objects.filter(status='Open'))
    page, base_query = paginate(request, tickets, per_page=16)
    return render(request, 'ServiceDesk/index.html', context={
        'tickets': page,
        'base_query': base_query,
        'page_title': 'Открытые тикеты',
        **filter_context,
    })


def ticket_list_resolved(request):
    tickets, filter_context = apply_ticket_filters(
        request, Ticket.objects.filter(status='Resolved'))
    page, base_query = paginate(request, tickets, per_page=10)
    return render(request, 'ServiceDesk/index2.html', context={
        'tickets': page,
        'base_query': base_query,
        'page_title': 'Тикеты на рассмотрении',
        **filter_context,
    })


def ticket_list_closed(request):
    tickets, filter_context = apply_ticket_filters(
        request, Ticket.objects.filter(status='Closed'))
    page, base_query = paginate(request, tickets, per_page=10)
    return render(request, 'ServiceDesk/index3.html', context={
        'tickets': page,
        'base_query': base_query,
        'page_title': 'Закрытые тикеты',
        **filter_context,
    })


def my_tickets(request):
    """Личная страница: тикеты, где пользователь автор или исполнитель."""
    if not request.user.is_authenticated:
        return redirect(f'{settings.LOGIN_URL}?next={request.path}')
    base = Ticket.objects.filter(
        Q(created_by=request.user) | Q(assigned_to=request.user))
    tickets, filter_context = apply_ticket_filters(request, base)
    page, base_query = paginate(request, tickets, per_page=16)
    return render(request, 'ServiceDesk/my_tickets.html', context={
        'tickets': page,
        'base_query': base_query,
        'page_title': 'Мои тикеты',
        **filter_context,
    })


def kanban(request):
    """Канбан-доска: три колонки по статусам."""
    columns = {}
    for status, _label in STATUS_CHOICES:
        tickets, _ = apply_ticket_filters(
            request, Ticket.objects.filter(status=status))
        columns[status] = {
            'label': STATUS_LABELS[status],
            'tickets': tickets[:50],
            'count': tickets.count(),
        }
    _, filter_context = apply_ticket_filters(request, Ticket.objects.all())
    return render(request, 'ServiceDesk/kanban.html', context={
        'columns': columns,
        'statuses': list(dict(STATUS_CHOICES).keys()),
        'page_title': 'Канбан-доска',
        'is_support': is_support(request.user),
        **filter_context,
    })


def ticket_move(request, slug):
    """Перемещение тикета между колонками канбана (POST, поддержка)."""
    if request.method != 'POST':
        return redirect('kanban_url')
    ticket = get_object_or_404(Ticket, slug=slug)
    if not is_support(request.user):
        messages.error(request, SUPPORT_REQUIRED_MESSAGE)
        return redirect('kanban_url')

    new_status = request.POST.get('status', '')
    if new_status in dict(STATUS_CHOICES) and new_status != ticket.status:
        ticket.status = new_status
        ticket.modified = timezone.now()
        ticket.save()
        messages.success(
            request,
            f'Тикет «{ticket.title}» перемещён: {STATUS_LABELS[new_status]}.')
    return redirect(request.POST.get('next', 'kanban_url'))


def ticket_export_csv(request):
    """Экспорт тикетов в CSV (для отчётов). Только поддержка."""
    if not is_support(request.user):
        messages.error(request, SUPPORT_REQUIRED_MESSAGE)
        return redirect('ticket_list_open_url')

    queryset, _ = apply_ticket_filters(request, Ticket.objects.all())

    buffer = io.StringIO()
    # BOM, чтобы Excel корректно распознал UTF-8.
    buffer.write('\ufeff')
    writer = csv.writer(buffer)
    writer.writerow([
        'ID', 'Заголовок', 'Описание', 'Статус', 'Приоритет', 'Категория',
        'Автор', 'Исполнитель', 'Email', 'Создан', 'Изменён', 'Дедлайн SLA',
        'Решение',
    ])
    for t in queryset.select_related('created_by', 'assigned_to', 'category'):
        writer.writerow([
            t.id, t.title, t.description, t.get_status_display(),
            t.get_priority_display(), t.category or '',
            t.created_by or '', t.assigned_to or '', t.email_address or '',
            t.created.strftime('%Y-%m-%d %H:%M'),
            t.modified.strftime('%Y-%m-%d %H:%M') if t.modified else '',
            t.deadline.strftime('%Y-%m-%d %H:%M') if t.deadline else '',
            t.resolution or '',
        ])
    response = HttpResponse(buffer.getvalue(), content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = 'attachment; filename="tickets.csv"'
    return response


# ---------------------------------------------------------------------------
# Статистика
# ---------------------------------------------------------------------------

def ticket_stats(request):
    from .stats import get_dashboard_stats

    stats = get_dashboard_stats()

    by_category = (
        Ticket.objects.exclude(category__isnull=True)
        .values('category__name')
        .annotate(count=Count('pk'))
        .order_by('-count')
    )

    metric_hours = stats['avg_resolution_hours']

    # Топ исполнителей по числу тикетов в работе.
    top_assignees = (
        Ticket.objects.exclude(assigned_to__isnull=True)
        .exclude(status='Closed')
        .values('assigned_to__username')
        .annotate(count=Count('pk'))
        .order_by('-count')[:5]
    )

    # Динамика создания тикетов за последние 14 дней (для графика).
    today = timezone.localdate()
    days_ago = today - datetime.timedelta(days=13)
    daily_counts = dict(
        Ticket.objects.filter(created__date__gte=days_ago)
        .annotate(day=TruncDate('created'))
        .values('day')
        .annotate(count=Count('pk'))
        .values_list('day', 'count')
    )
    daily_series = [
        {'date': (days_ago + datetime.timedelta(days=i)).strftime('%d.%m'),
         'count': daily_counts.get(
             days_ago + datetime.timedelta(days=i), 0)}
        for i in range(14)
    ]

    # Данные для графиков (отдаются в шаблон одним JSON-блоком).
    charts_data = {
        'daily': [{'label': d['date'], 'count': d['count']}
                  for d in daily_series],
        'status': [
            {'label': 'Открытые', 'count': stats['open']},
            {'label': 'На рассмотрении', 'count': stats['resolved']},
            {'label': 'Закрытые', 'count': stats['closed']},
        ],
        'categories': [{'label': row['category__name'], 'count': row['count']}
                       for row in by_category],
        'assignees': [{'label': row['assigned_to__username'],
                       'count': row['count']}
                      for row in top_assignees],
    }

    return render(request, 'ServiceDesk/ticket_stats.html', context={
        'tickets_open': stats['open'],
        'tickets_closed': stats['closed'],
        'tickets_resolved': stats['resolved'],
        'tickets': stats['total'],
        'metric_hours': metric_hours,
        'metric_minutes': metric_hours * 60,
        'tickets_overdue': stats['overdue'],
        'by_category': by_category,
        'top_assignees': top_assignees,
        'daily_series': daily_series,
        'charts_data': charts_data,
    })


# ---------------------------------------------------------------------------
# Детальная страница, создание, редактирование, удаление
# ---------------------------------------------------------------------------

class TicketDetail(View):
    template = 'ServiceDesk/ticket_detail.html'

    def get(self, request, slug):
        ticket = get_object_or_404(Ticket, slug__iexact=slug)
        ratings = ticket.ratings.aggregate(avg=Avg('stars'), total=Count('id'))
        my_rating = None
        if request.user.is_authenticated:
            my_rating = ticket.ratings.filter(user=request.user).first()
        return render(request, self.template, context={
            'ticket': ticket,
            'admin_object': ticket,
            'detail': True,
            'comments': ticket.comments.select_related('author').all(),
            'attachments': ticket.attachments.select_related('uploaded_by').all(),
            'comment_form': UpdatedTicketForm(),
            'is_support': is_support(request.user),
            'can_edit': can_edit_ticket(request.user, ticket),
            'support_users': User.objects.filter(
                is_staff=True) | User.objects.filter(groups__name='Support'),
            'canned_responses': CannedResponse.objects.all(),
            'related_articles': find_related_articles(
                f'{ticket.title} {ticket.description}'),
            'avg_stars': ratings['avg'],
            'ratings_total': ratings['total'],
            'my_rating': my_rating,
        })


class TicketCreate(View):
    def get(self, request):
        form = TicketForm()
        return render(request, 'ServiceDesk/ticket_create_form.html',
                      context={'form': form})

    def post(self, request):
        bound_form = TicketForm(request.POST)

        if bound_form.is_valid():
            new_ticket = bound_form.save(commit=False)
            if request.user.is_authenticated:
                new_ticket.created_by = request.user

            # Автоматический приоритет по тексту заявки.
            if bound_form.cleaned_data.get('priority_auto'):
                priority, matched = suggest_priority(
                    f'{new_ticket.title} {new_ticket.description}')
                new_ticket.priority = priority
                new_ticket.priority_auto = True
            else:
                new_ticket.priority_auto = False

            new_ticket.save()
            save_attachments(request, new_ticket)
            notify_by_email(
                new_ticket,
                'Ваша проблема зарегистрирована',
                f'Заявка «{new_ticket.title}» принята в работу. '
                f'Номер тикета: {new_ticket.id}.')
            # Уведомление в Telegram-чат поддержки (если настроен).
            telegram.notify_new_ticket(new_ticket)
            return redirect(new_ticket)

        return render(request, 'ServiceDesk/ticket_create_form.html',
                      context={'form': bound_form})


class TicketResolute(SupportRequiredMixin, View):
    def get(self, request, slug):
        ticket = get_object_or_404(Ticket, slug__exact=slug)
        bound_form2 = TicketForm(instance=ticket)
        bound_form = TicketForm2(instance=ticket)
        return render(request, 'ServiceDesk/ticket_resolution.html',
                      context={'form2': bound_form, 'ticket': ticket,
                               'form': bound_form2,
                               'canned_responses': CannedResponse.objects.all(),
                               'related_articles': find_related_articles(
                                   f'{ticket.title} {ticket.description}'),
                               })

    def post(self, request, slug):
        ticket = get_object_or_404(Ticket, slug__exact=slug)
        bound_form = TicketForm2(request.POST, instance=ticket)

        if bound_form.is_valid():
            # Сначала сохраняем решение, затем отмечаем тикет
            # обновлённым и закрытым. `created` не должно меняться.
            ticket = bound_form.save(commit=False)
            ticket.modified = timezone.now()
            ticket.status = 'Closed'
            ticket.save()

            notify_by_email(
                ticket,
                'Решение проблемы:',
                ticket.resolution)

            # Уведомляем автора тикета о решении.
            if (ticket.created_by_id
                    and ticket.created_by_id != request.user.pk):
                notify(ticket.created_by, 'resolved', ticket,
                       f'Ваша заявка «{ticket.title}» решена — '
                       f'поставьте оценку работе поддержки')
            # Личное уведомление в Telegram (если у автора указан chat ID).
            telegram.notify_ticket_resolved(ticket)

            return redirect(ticket)

        return render(request, 'ServiceDesk/ticket_resolution.html',
                      context={'form2': bound_form, 'ticket': ticket})


class TicketUpdate(TicketOwnerOrSupportRequiredMixin, View):
    def get(self, request, slug):
        ticket = get_object_or_404(Ticket, slug__exact=slug)
        bound_form = TicketForm(instance=ticket)
        return render(request, 'ServiceDesk/ticket_update_form.html',
                      context={'form': bound_form, 'ticket': ticket})

    def post(self, request, slug):
        ticket = get_object_or_404(Ticket, slug__exact=slug)
        bound_form = TicketForm(request.POST, instance=ticket)

        if bound_form.is_valid():
            # `created` не должно меняться, `modified` — время обновления.
            ticket = bound_form.save(commit=False)
            ticket.modified = timezone.now()

            # Автоматический приоритет по тексту заявки.
            if bound_form.cleaned_data.get('priority_auto'):
                priority, _matched = suggest_priority(
                    f'{ticket.title} {ticket.description}')
                ticket.priority = priority
                ticket.priority_auto = True
            else:
                ticket.priority_auto = False

            ticket.save()

            notify_by_email(
                ticket,
                'Ваша проблема обновлена',
                ticket.description)

            return redirect(ticket)

        return render(request, 'ServiceDesk/ticket_update_form.html',
                      context={'form': bound_form, 'ticket': ticket})


class TicketDelete(SupportRequiredMixin, DeleteView):
    model = Ticket
    success_url = '/'
    template_name = 'ServiceDesk/ticket_delete_form.html'

    def get(self, request, *args, **kwargs):
        self.object = self.get_object()
        return render(request, self.template_name,
                      context={'ticket': self.object, 'object': self.object})


# ---------------------------------------------------------------------------
# Комментарии, вложения, назначение исполнителя
# ---------------------------------------------------------------------------

class TicketComment(LoginRequiredMixin, View):
    """Добавление комментария к тикету."""

    def post(self, request, slug):
        ticket = get_object_or_404(Ticket, slug=slug)
        form = UpdatedTicketForm(request.POST)
        if form.is_valid():
            comment = form.save(commit=False)
            comment.ticket = ticket
            comment.author = request.user
            comment.save()
            ticket.modified = timezone.now()
            ticket.save(update_fields=['modified'])

            # Уведомляем вторую сторону переписки.
            if ticket.created_by_id and ticket.created_by_id != request.user.id:
                notify(ticket.created_by, 'comment', ticket,
                       f'Новый комментарий к заявке «{ticket.title}»')
            elif (ticket.assigned_to_id
                    and ticket.assigned_to_id != request.user.id):
                notify(ticket.assigned_to, 'comment', ticket,
                       f'Новый комментарий к заявке «{ticket.title}»')

            messages.success(request, 'Комментарий добавлен.')
        else:
            messages.error(request, 'Комментарий не пустой, пожалуйста.')
        return redirect(ticket)


class TicketAttach(LoginRequiredMixin, View):
    """Загрузка вложений к тикету (автор тикета или поддержка)."""

    def post(self, request, slug):
        ticket = get_object_or_404(Ticket, slug=slug)
        if not can_edit_ticket(request.user, ticket):
            messages.error(request, 'Файлы к чужому тикету загружать нельзя.')
            return redirect(ticket)
        save_attachments(request, ticket)
        return redirect(ticket)


class AttachmentDelete(View):
    """Удаление вложения: автор файла или поддержка."""

    def post(self, request, slug, pk):
        ticket = get_object_or_404(Ticket, slug=slug)
        attachment = get_object_or_404(ticket.attachments, pk=pk)
        allowed = is_support(request.user) or (
            request.user.is_authenticated
            and attachment.uploaded_by_id == request.user.id)
        if not allowed:
            messages.error(request, 'Удалить вложение может только его автор '
                                    'или поддержка.')
        else:
            attachment.file.delete(save=False)
            attachment.delete()
            messages.success(request, 'Вложение удалено.')
        return redirect(ticket)


class TicketAssign(SupportRequiredMixin, View):
    """Назначение исполнителя (только поддержка)."""

    def post(self, request, slug):
        ticket = get_object_or_404(Ticket, slug=slug)
        username = request.POST.get('assigned_to', '')
        if username:
            assignee = User.objects.filter(username=username).first()
            ticket.assigned_to = assignee
            if assignee and assignee.pk != request.user.pk:
                notify(assignee, 'assigned', ticket,
                       f'Вам назначена заявка «{ticket.title}»')
            if assignee:
                # Автору — личное уведомление в Telegram (если настроен).
                telegram.notify_ticket_assigned(ticket)
        else:
            ticket.assigned_to = None
        ticket.modified = timezone.now()
        ticket.save(update_fields=['assigned_to', 'modified'])
        messages.success(request, 'Исполнитель обновлён.')
        return redirect(ticket)


class SupportDashboard(SupportRequiredMixin, View):
    """Рабочий стол поддержки: мои задачи, просрочки, без исполнителя,
    тикеты, ожидающие ответа поддержки."""

    def get(self, request):
        user = request.user
        active = (Ticket.objects.exclude(status='Closed')
                  .select_related('created_by', 'assigned_to', 'category'))

        # Мои задачи: назначены мне и не закрыты.
        my_tasks = active.filter(assigned_to=user).order_by(
            'priority', 'created')

        # Просроченные по SLA (считаем по дедлайну тикета).
        now = timezone.now()
        overdue = [t for t in active if t.deadline and t.deadline < now]
        overdue.sort(key=lambda t: t.deadline)

        # Без исполнителя.
        unassigned = active.filter(assigned_to__isnull=True).order_by(
            'priority', 'created')[:10]

        # Ожидают ответа поддержки: последний комментарий — от клиента.
        awaiting_reply = []
        for ticket in active.order_by('-modified')[:100]:
            last_comment = ticket.comments.order_by('-date').first()
            if last_comment and last_comment.author_id:
                if not is_support(last_comment.author):
                    awaiting_reply.append(ticket)

        return render(request, 'ServiceDesk/support_dashboard.html', context={
            'my_tasks': my_tasks,
            'overdue': overdue[:10],
            'unassigned': unassigned,
            'awaiting_reply': awaiting_reply[:10],
            'active_count': active.count(),
            'page_title': 'Рабочий стол поддержки',
        })


def database(request):
    tickets = Ticket.objects.filter(status='Closed').order_by('-modified')
    page, base_query = paginate(request, tickets, per_page=10)
    return render(request, 'ServiceDesk/index3.html',
                  context={'tickets': page, 'base_query': base_query})


# ---------------------------------------------------------------------------
# База знаний
# ---------------------------------------------------------------------------

def article_list(request):
    """Список статей базы знаний с поиском и фильтром по категориям."""
    articles = KnowledgeArticle.objects.filter(
        published=True).select_related('category')

    search = request.GET.get('search', '').strip()
    if search:
        articles = articles.filter(
            Q(title__icontains=search)
            | Q(summary__icontains=search)
            | Q(content__icontains=search)
            | Q(keywords__icontains=search)
        )

    category = request.GET.get('category', '')
    if category.isdigit():
        articles = articles.filter(category_id=int(category))

    page, base_query = paginate(request, articles, per_page=10)
    return render(request, 'ServiceDesk/kb_list.html', context={
        'articles': page,
        'base_query': base_query,
        'search': search,
        'categories': Category.objects.filter(
            articles__published=True).distinct(),
        'category': category,
        'page_title': 'База знаний',
    })


def article_detail(request, slug):
    """Страница статьи + счётчик просмотров и «похожие» статьи."""
    article = get_object_or_404(KnowledgeArticle, slug=slug, published=True)
    if request.method == 'GET':
        KnowledgeArticle.objects.filter(pk=article.pk).update(
            views=article.views + 1)
        article.views += 1
    return render(request, 'ServiceDesk/kb_detail.html', context={
        'article': article,
        'similar_articles': [
            pair for pair in find_related_articles(article.title, limit=5)
            if pair[0].pk != article.pk
        ][:4],
        'page_title': article.title,
    })


def article_useful(request, slug):
    """Отметка «статья помогла» (POST)."""
    if request.method != 'POST':
        return redirect('kb_article_detail_url', slug=slug)
    article = get_object_or_404(KnowledgeArticle, slug=slug, published=True)
    KnowledgeArticle.objects.filter(pk=article.pk).update(
        useful_count=article.useful_count + 1)
    messages.success(request, 'Спасибо! Отметка учтена.')
    return redirect(article)


def article_suggestions(request):
    """JSON-подсказки статей по тексту (для формы создания тикета).

    GET ?text=... → [{"title": ..., "url": ..., "summary": ...}, ...]
    """
    text = request.GET.get('text', '')
    articles = find_related_articles(text, limit=5)
    return JsonResponse({'articles': [
        {
            'title': article.title,
            'url': article.get_absolute_url(),
            'summary': article.summary,
            'score': score,
        }
        for article, score in articles
    ]})


def priority_suggest(request):
    """JSON: рекомендуемый приоритет по тексту заявки.

    GET ?text=... → {"priority": 2, "matched": ["не работает", ...]}
    """
    text = request.GET.get('text', '')
    priority, matched = suggest_priority(text)
    return JsonResponse({'priority': priority, 'matched': matched[:5]})


def health(request):
    """Точка health-check для мониторинга."""
    return JsonResponse({'status': 'ok', 'service': 'service-desk'})


# ---------------------------------------------------------------------------
# Личный кабинет и уведомления
# ---------------------------------------------------------------------------

@login_required
def profile(request):
    """Личный кабинет: статистика пользователя и быстрые ссылки."""
    user = request.user

    # Сохранение telegram chat ID.
    if request.method == 'POST':
        chat_id = request.POST.get('telegram_chat_id', '').strip()[:64]
        settings_obj, _created = UserSettings.objects.get_or_create(user=user)
        settings_obj.telegram_chat_id = chat_id
        settings_obj.save(update_fields=['telegram_chat_id'])
        messages.success(request, 'Настройки сохранены.')
        return redirect('profile_url')

    created = Ticket.objects.filter(created_by=user).count()
    assigned = Ticket.objects.filter(assigned_to=user).count()
    closed_for_user = Ticket.objects.filter(
        Q(created_by=user) | Q(assigned_to=user), status='Closed').count()
    ratings = TicketRating.objects.filter(user=user).aggregate(
        avg=Avg('stars'))
    user_settings = getattr(user, 'settings', None)
    return render(request, 'ServiceDesk/profile.html', context={
        'created_count': created,
        'assigned_count': assigned,
        'closed_count': closed_for_user,
        'my_avg_stars': ratings['avg'],
        'telegram_chat_id': (user_settings.telegram_chat_id
                             if user_settings else ''),
        'telegram_enabled': telegram.is_enabled(),
        'page_title': 'Личный кабинет',
    })


def notification_list(request):
    """Список уведомлений пользователя + отметка всех как прочитанных."""
    if request.method == 'POST':
        Notification.objects.filter(user=request.user, is_read=False).update(
            is_read=True)
        messages.success(request, 'Все уведомления отмечены прочитанными.')
        return redirect('notification_list_url')

    notifications = (Notification.objects
                     .filter(user=request.user)
                     .select_related('ticket')[:100])
    return render(request, 'ServiceDesk/notifications.html', context={
        'notifications': notifications,
        'unread': Notification.objects.filter(
            user=request.user, is_read=False).count(),
        'page_title': 'Уведомления',
    })


class TicketRate(LoginRequiredMixin, View):
    """Оценка качества поддержки по решённому тикету."""

    def post(self, request, slug):
        ticket = get_object_or_404(Ticket, slug=slug)
        if ticket.status != 'Closed':
            messages.error(request,
                           'Оценить можно только решённую (закрытую) заявку.')
            return redirect(ticket)

        try:
            stars = int(request.POST.get('stars', 0))
        except (TypeError, ValueError):
            stars = 0
        if stars not in range(1, 6):
            messages.error(request, 'Выберите оценку от 1 до 5 звёзд.')
            return redirect(ticket)

        comment = request.POST.get('comment', '').strip()[:2000]
        rating, created_flag = TicketRating.objects.get_or_create(
            ticket=ticket, user=request.user,
            defaults={'stars': stars, 'comment': comment})
        if not created_flag:
            # Повторная оценка заменяет предыдущую.
            rating.stars = stars
            rating.comment = comment
            rating.save(update_fields=['stars', 'comment'])
            messages.success(request, 'Ваша оценка обновлена.')
        else:
            messages.success(request, 'Спасибо за оценку!')
        return redirect(ticket)
