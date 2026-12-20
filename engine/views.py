import csv
import io

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.models import User
from django.core.mail import send_mail
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views import View
from django.views.generic import DeleteView

from .forms import TicketForm, TicketForm2, UpdatedTicketForm
from .models import PRIORITY_CHOICES, STATUS_CHOICES, Category, Ticket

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
    all_tickets = Ticket.objects.all()
    closed_tickets = all_tickets.filter(status='Closed')

    tickets_open = all_tickets.filter(status='Open').count()
    tickets_resolved = all_tickets.filter(status='Resolved').count()
    tickets_closed = closed_tickets.count()

    # Среднее время решения считаем только по тикетам, у которых
    # есть дата изменения (сразу закрытые при создании — без неё).
    resolved_tickets = [t for t in closed_tickets if t.modified is not None]
    total_seconds = sum(
        (t.modified - t.created).total_seconds() for t in resolved_tickets
    )
    if resolved_tickets:
        metric_hours = total_seconds / len(resolved_tickets) / (60 * 60)
    else:
        metric_hours = 0
    metric_minutes = metric_hours * 60

    # Просроченные SLA и разбивка по категориям.
    overdue = [t for t in all_tickets if t.is_overdue]
    by_category = (
        all_tickets.exclude(category__isnull=True)
        .values('category__name')
        .annotate(count=Count('pk'))
        .order_by('-count')
    )

    return render(request, 'ServiceDesk/ticket_stats.html', context={
        'tickets_open': tickets_open,
        'tickets_closed': tickets_closed,
        'tickets_resolved': tickets_resolved,
        'tickets': all_tickets.count(),
        'metric_hours': metric_hours,
        'metric_minutes': metric_minutes,
        'tickets_overdue': len(overdue),
        'by_category': by_category,
    })


# ---------------------------------------------------------------------------
# Детальная страница, создание, редактирование, удаление
# ---------------------------------------------------------------------------

class TicketDetail(View):
    template = 'ServiceDesk/ticket_detail.html'

    def get(self, request, slug):
        ticket = get_object_or_404(Ticket, slug__iexact=slug)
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
            new_ticket.save()
            save_attachments(request, new_ticket)
            notify_by_email(
                new_ticket,
                'Ваша проблема зарегистрирована',
                f'Заявка «{new_ticket.title}» принята в работу. '
                f'Номер тикета: {new_ticket.id}.')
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
                               'form': bound_form2})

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
        else:
            ticket.assigned_to = None
        ticket.modified = timezone.now()
        ticket.save(update_fields=['assigned_to', 'modified'])
        messages.success(request, 'Исполнитель обновлён.')
        return redirect(ticket)


def database(request):
    tickets = Ticket.objects.filter(status='Closed').order_by('-modified')
    page, base_query = paginate(request, tickets, per_page=10)
    return render(request, 'ServiceDesk/index3.html',
                  context={'tickets': page, 'base_query': base_query})
