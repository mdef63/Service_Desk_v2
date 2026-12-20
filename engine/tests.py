import datetime
import urllib.parse
from io import StringIO

from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import (
    Category,
    KnowledgeArticle,
    Notification,
    Ticket,
    TicketRating,
    TotpCredential,
    UpdatedTicket,
    UserSettings,
)


class TicketModelTest(TestCase):

    def test_slug_generated_from_title(self):
        ticket = Ticket.objects.create(title='Принтер не печатает',
                                       description='Описание проблемы')
        self.assertEqual(ticket.slug, 'принтер-не-печатает')

    def test_duplicate_titles_get_unique_slugs(self):
        first = Ticket.objects.create(title='Ошибка', description='Первая заявка')
        second = Ticket.objects.create(title='Ошибка', description='Вторая заявка')
        self.assertEqual(first.slug, 'ошибка')
        self.assertEqual(second.slug, 'ошибка-2')


class TicketCreateTest(TestCase):

    def test_create_ticket(self):
        response = self.client.post(reverse('ticket_create_url'), {
            'title': 'Новая заявка',
            'description': 'Описание проблемы',
            'priority': 3,
            'status': 'Open',
            'email_address': 'user@example.com',
        })
        self.assertEqual(response.status_code, 302)
        ticket = Ticket.objects.get(title='Новая заявка')
        self.assertEqual(ticket.slug, 'новая-заявка')
        self.assertEqual(response.url, ticket.get_absolute_url())


class TicketListTest(TestCase):

    def setUp(self):
        Ticket.objects.create(title='Принтер', description='не печатает',
                              status='Open')
        Ticket.objects.create(title='Принтер', description='сломан',
                              status='Closed')

    def test_search_keeps_status_filter(self):
        # Поиск не должен «терять» фильтр по статусу открытых тикетов
        response = self.client.get(reverse('ticket_list_open_url'),
                                   {'search': 'Принтер'})
        tickets = response.context['tickets'].object_list
        self.assertEqual(len(tickets), 1)
        self.assertEqual(tickets[0].status, 'Open')


class TicketStatsTest(TestCase):

    def test_stats_without_closed_tickets(self):
        # Раньше здесь происходило деление на ноль
        Ticket.objects.create(title='Открытая заявка', description='Описание')
        response = self.client.get(reverse('ticket_stats_url'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['tickets_closed'], 0)
        self.assertEqual(response.context['metric_hours'], 0)

    def test_average_resolution_time(self):
        ticket = Ticket.objects.create(title='Закрытая заявка',
                                       description='Описание',
                                       status='Closed')
        created = timezone.now() - datetime.timedelta(hours=2)
        Ticket.objects.filter(pk=ticket.pk).update(
            created=created,
            modified=created + datetime.timedelta(hours=1),
        )
        response = self.client.get(reverse('ticket_stats_url'))
        self.assertEqual(response.context['tickets_closed'], 1)
        self.assertAlmostEqual(response.context['metric_hours'], 1.0)


class TicketStaffActionsTest(TestCase):

    def setUp(self):
        self.user = User.objects.create_user('staffer', password='testpass123',
                                             is_staff=True)
        self.ticket = Ticket.objects.create(title='Тестовая заявка',
                                            description='Описание проблемы',
                                            email_address='user@example.com')

    def update_data(self, title='Тестовая заявка 2'):
        return {
            'title': title,
            'description': 'Обновленное описание',
            'priority': 2,
            'status': 'Open',
            'email_address': 'user@example.com',
        }

    def test_update_requires_login(self):
        response = self.client.post(
            reverse('ticket_update_url', kwargs={'slug': self.ticket.slug}),
            self.update_data(),
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn('/accounts/login/', response['Location'])

    def test_update_sets_modified_and_keeps_created(self):
        # created не должно меняться при обновлении, modified — ставится
        self.client.force_login(self.user)
        created_before = self.ticket.created
        response = self.client.post(
            reverse('ticket_update_url', kwargs={'slug': self.ticket.slug}),
            self.update_data(),
        )
        self.assertEqual(response.status_code, 302)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.created, created_before)
        self.assertIsNotNone(self.ticket.modified)
        self.assertEqual(self.ticket.title, 'Тестовая заявка 2')
        self.assertEqual(len(mail.outbox), 1)

    def test_resolute_closes_ticket(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse('ticket_resolute_url', kwargs={'slug': self.ticket.slug}),
            {'resolution': 'Заменили кабель'},
        )
        self.assertEqual(response.status_code, 302)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, 'Closed')
        self.assertEqual(self.ticket.resolution, 'Заменили кабель')
        self.assertIsNotNone(self.ticket.modified)
        self.assertEqual(len(mail.outbox), 1)

    def test_delete(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse('ticket_delete_url', kwargs={'slug': self.ticket.slug}),
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Ticket.objects.count(), 0)

    def test_logout_requires_post(self):
        # С Django 5.x выход только POST-запросом
        self.client.force_login(self.user)
        get_response = self.client.get(reverse('logout'))
        self.assertEqual(get_response.status_code, 405)

        post_response = self.client.post(reverse('logout'))
        self.assertEqual(post_response.status_code, 302)

        # после выхода защищённая страница ведёт на вход
        response = self.client.get(
            reverse('ticket_update_url', kwargs={'slug': self.ticket.slug}))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/accounts/login/', response['Location'])

    def test_detail_page_renders(self):
        response = self.client.get(
            reverse('ticket_detail_url', kwargs={'slug': self.ticket.slug}))
        self.assertEqual(response.status_code, 200)


class AuthPagesTest(TestCase):

    def test_login_page_renders(self):
        response = self.client.get(reverse('login'))
        self.assertEqual(response.status_code, 200)

    def test_signup_page_renders(self):
        response = self.client.get(reverse('signup_url'))
        self.assertEqual(response.status_code, 200)

    def test_login_redirects_to_open_list(self):
        # Без next вход ведёт на список открытых тикетов,
        # а не на несуществующий /accounts/profile/.
        User.objects.create_user('client', password='testpass123')
        response = self.client.post(reverse('login'), {
            'username': 'client', 'password': 'testpass123'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'],
                         reverse('ticket_list_open_url'))


# ---------------------------------------------------------------------------
# Новые фичи
# ---------------------------------------------------------------------------


class SLATest(TestCase):

    def test_deadline_depends_on_priority(self):
        ticket = Ticket.objects.create(title='Срочно', description='Пожар',
                                       priority=1)
        self.assertEqual(ticket.sla_hours, 4)
        self.assertEqual(ticket.deadline,
                         ticket.created + datetime.timedelta(hours=4))

    def test_overdue_flag(self):
        ticket = Ticket.objects.create(title='Старая', description='Описание',
                                       priority=1)
        Ticket.objects.filter(pk=ticket.pk).update(
            created=timezone.now() - datetime.timedelta(hours=10))
        ticket.refresh_from_db()
        self.assertTrue(ticket.is_overdue)

        ticket.status = 'Closed'
        ticket.save()
        ticket.refresh_from_db()
        self.assertFalse(ticket.is_overdue)


class FiltersAndSortingTest(TestCase):

    def setUp(self):
        # Категории уже есть в базе знаний (сид-миграция).
        self.hardware, _ = Category.objects.get_or_create(name='Оборудование')
        self.software, _ = Category.objects.get_or_create(name='Софт')
        Ticket.objects.create(title='Принтер', description='не печатает',
                              priority=3, category=self.hardware)
        Ticket.objects.create(title='Excel падает', description='при сохранении',
                              priority=1, category=self.software)

    def test_filter_by_category(self):
        response = self.client.get(reverse('ticket_list_open_url'),
                                   {'category': self.hardware.id})
        tickets = response.context['tickets'].object_list
        self.assertEqual(len(tickets), 1)
        self.assertEqual(tickets[0].title, 'Принтер')

    def test_filter_by_priority(self):
        response = self.client.get(reverse('ticket_list_open_url'),
                                   {'priority': '1'})
        tickets = response.context['tickets'].object_list
        self.assertEqual(len(tickets), 1)
        self.assertEqual(tickets[0].title, 'Excel падает')

    def test_sorting_by_title(self):
        response = self.client.get(reverse('ticket_list_open_url'),
                                   {'sort': 'title'})
        titles = [t.title for t in response.context['tickets'].object_list]
        self.assertEqual(titles, sorted(titles))


class MyTicketsTest(TestCase):

    def setUp(self):
        self.user = User.objects.create_user('client', password='testpass123')
        self.other = User.objects.create_user('other', password='testpass123')
        Ticket.objects.create(title='Мой тикет', description='Описание',
                              created_by=self.user)
        Ticket.objects.create(title='Чужой тикет', description='Описание',
                              created_by=self.other)

    def test_my_tickets_shows_only_own(self):
        self.client.force_login(self.user)
        response = self.client.get(reverse('my_tickets_url'))
        tickets = response.context['tickets'].object_list
        self.assertEqual([t.title for t in tickets], ['Мой тикет'])

    def test_my_tickets_requires_login(self):
        response = self.client.get(reverse('my_tickets_url'))
        self.assertEqual(response.status_code, 302)
        self.assertIn('/accounts/login/', response['Location'])


class KanbanTest(TestCase):

    def setUp(self):
        self.staff = User.objects.create_user('staffer', password='testpass123',
                                              is_staff=True)
        self.ticket = Ticket.objects.create(title='Канбан-тикет',
                                            description='Описание')

    def test_kanban_renders(self):
        response = self.client.get(reverse('kanban_url'))
        self.assertEqual(response.status_code, 200)
        self.assertIn('Open', response.context['columns'])

    def test_staff_can_move_ticket(self):
        self.client.force_login(self.staff)
        response = self.client.post(
            reverse('ticket_move_url', kwargs={'slug': self.ticket.slug}),
            {'status': 'Resolved'})
        self.assertEqual(response.status_code, 302)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, 'Resolved')

    def test_regular_user_cannot_move(self):
        user = User.objects.create_user('client', password='testpass123')
        self.client.force_login(user)
        self.client.post(
            reverse('ticket_move_url', kwargs={'slug': self.ticket.slug}),
            {'status': 'Closed'})
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, 'Open')


class CommentAndAttachmentTest(TestCase):

    def setUp(self):
        self.user = User.objects.create_user('client', password='testpass123')
        self.staff = User.objects.create_user('staffer', password='testpass123',
                                              is_staff=True)
        self.ticket = Ticket.objects.create(title='Тикет', description='Описание',
                                            created_by=self.user)

    def test_add_comment(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse('ticket_comment_url', kwargs={'slug': self.ticket.slug}),
            {'Resolve': 'Есть новости?'})
        self.assertEqual(response.status_code, 302)
        comment = UpdatedTicket.objects.get()
        self.assertEqual(comment.author, self.user)
        self.assertEqual(comment.ticket, self.ticket)

    def test_comment_requires_login(self):
        response = self.client.post(
            reverse('ticket_comment_url', kwargs={'slug': self.ticket.slug}),
            {'Resolve': 'Аноним'})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(UpdatedTicket.objects.count(), 0)

    def test_upload_attachment(self):
        self.client.force_login(self.user)
        file = SimpleUploadedFile('screen.png', b'\x89PNG fake')
        response = self.client.post(
            reverse('ticket_attach_url', kwargs={'slug': self.ticket.slug}),
            {'attachments': [file, file]})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.ticket.attachments.count(), 2)

    def test_uploader_can_delete_own_attachment(self):
        self.client.force_login(self.user)
        attachment = self.ticket.attachments.create(
            file=SimpleUploadedFile('a.txt', b'data'),
            uploaded_by=self.user)
        response = self.client.post(reverse(
            'attachment_delete_url',
            kwargs={'slug': self.ticket.slug, 'pk': attachment.pk}))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.ticket.attachments.count(), 0)


class AssignTest(TestCase):

    def setUp(self):
        self.staff = User.objects.create_user('support1', password='testpass123',
                                              is_staff=True)
        self.ticket = Ticket.objects.create(title='Тикет', description='Описание')

    def test_assign_ticket(self):
        self.client.force_login(self.staff)
        response = self.client.post(
            reverse('ticket_assign_url', kwargs={'slug': self.ticket.slug}),
            {'assigned_to': 'support1'})
        self.assertEqual(response.status_code, 302)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.assigned_to, self.staff)

    def test_non_staff_cannot_assign(self):
        user = User.objects.create_user('client', password='testpass123')
        self.client.force_login(user)
        self.client.post(
            reverse('ticket_assign_url', kwargs={'slug': self.ticket.slug}),
            {'assigned_to': 'support1'})
        self.ticket.refresh_from_db()
        self.assertIsNone(self.ticket.assigned_to)


class PermissionsTest(TestCase):

    def setUp(self):
        self.author = User.objects.create_user('author', password='testpass123')
        self.stranger = User.objects.create_user('stranger', password='testpass123')
        self.ticket = Ticket.objects.create(title='Чужой', description='Описание',
                                            created_by=self.author)

    def test_author_can_update_own_ticket(self):
        self.client.force_login(self.author)
        response = self.client.post(
            reverse('ticket_update_url', kwargs={'slug': self.ticket.slug}),
            {'title': 'Чужой 2', 'description': 'Описание', 'priority': 3,
             'status': 'Open', 'email_address': ''})
        self.assertEqual(response.status_code, 302)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.title, 'Чужой 2')

    def test_stranger_cannot_update(self):
        self.client.force_login(self.stranger)
        self.client.post(
            reverse('ticket_update_url', kwargs={'slug': self.ticket.slug}),
            {'title': 'Взлом', 'description': 'Описание', 'priority': 3,
             'status': 'Open', 'email_address': ''})
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.title, 'Чужой')

    def test_non_staff_cannot_delete_or_resolve(self):
        user = User.objects.create_user('client', password='testpass123')
        self.client.force_login(user)
        response = self.client.post(
            reverse('ticket_delete_url', kwargs={'slug': self.ticket.slug}))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Ticket.objects.count(), 1)


class CsvExportTest(TestCase):

    def setUp(self):
        self.staff = User.objects.create_user('staffer', password='testpass123',
                                              is_staff=True)
        Ticket.objects.create(title='Тикет для экспорта', description='Описание')

    def test_export_contains_tickets(self):
        self.client.force_login(self.staff)
        response = self.client.get(reverse('ticket_export_csv_url'))
        self.assertEqual(response.status_code, 200)
        self.assertIn('text/csv', response['Content-Type'])
        content = response.content.decode('utf-8-sig')
        self.assertIn('Тикет для экспорта', content)

    def test_export_requires_support(self):
        response = self.client.get(reverse('ticket_export_csv_url'))
        self.assertEqual(response.status_code, 302)


class ApiTest(TestCase):

    def setUp(self):
        self.staff = User.objects.create_user('staffer', password='testpass123',
                                              is_staff=True)
        Ticket.objects.create(title='АПИ-тикет', description='Описание')

    def test_list_public(self):
        response = self.client.get('/api/tickets/')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['count'], 1)
        self.assertEqual(data['results'][0]['title'], 'АПИ-тикет')
        self.assertIn('deadline', data['results'][0])

    def test_filter_by_status(self):
        response = self.client.get('/api/tickets/', {'status': 'Closed'})
        self.assertEqual(response.json()['count'], 0)

    def test_create_requires_auth(self):
        response = self.client.post('/api/tickets/', {
            'title': 'Новый', 'description': 'Описание'})
        self.assertIn(response.status_code, (401, 403))

    def test_staff_can_create(self):
        self.client.force_login(self.staff)
        response = self.client.post('/api/tickets/', {
            'title': 'Новый из АПИ', 'description': 'Описание', 'priority': 2},
            content_type='application/json')
        self.assertEqual(response.status_code, 201)
        ticket = Ticket.objects.get(title='Новый из АПИ')
        self.assertEqual(ticket.created_by, self.staff)


class TwoFactorTest(TestCase):

    def setUp(self):
        self.user = User.objects.create_user('twofa', password='testpass123')
        # Секрет TOTP — минимум 128 бит (32 символа base32).
        self.secret = 'JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP'
        TotpCredential.objects.create(user=self.user, secret=self.secret)

    def test_login_redirects_to_2fa(self):
        import pyotp
        response = self.client.post(reverse('login'), {
            'username': 'twofa', 'password': 'testpass123'})
        self.assertEqual(response.status_code, 302)
        self.assertIn('/accounts/2fa/', response['Location'])
        # Ещё не вошли:
        self.assertFalse(response.wsgi_request.user.is_authenticated)

        code = pyotp.TOTP(self.secret).now()
        response = self.client.post(reverse('two_factor_verify'), {'code': code})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.wsgi_request.user.is_authenticated)

    def test_wrong_code_rejected(self):
        self.client.post(reverse('login'), {
            'username': 'twofa', 'password': 'testpass123'})
        response = self.client.post(reverse('two_factor_verify'),
                                    {'code': '000000'}, follow=True)
        self.assertFalse(response.wsgi_request.user.is_authenticated)


@override_settings(LOGIN_RATELIMIT_COUNT=3)
class LoginRateLimitTest(TestCase):

    def setUp(self):
        cache.clear()
        User.objects.create_user('victim', password='testpass123')

    def tearDown(self):
        cache.clear()

    def test_too_many_attempts_blocked(self):
        url = reverse('login')
        for _ in range(3):
            self.client.post(url, {'username': 'victim',
                                   'password': 'неверный'})
        response = self.client.post(url, {'username': 'victim',
                                          'password': 'неверный'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Слишком много попыток входа')

    def test_successful_login_resets_counter(self):
        url = reverse('login')
        for _ in range(2):
            self.client.post(url, {'username': 'victim',
                                   'password': 'неверный'})
        response = self.client.post(url, {'username': 'victim',
                                          'password': 'testpass123'})
        self.assertEqual(response.status_code, 302)


# ---------------------------------------------------------------------------
# Автоматический приоритет
# ---------------------------------------------------------------------------


class AutoPriorityTest(TestCase):

    def create_url(self):
        return reverse('ticket_create_url')

    def test_critical_text_gets_priority_one(self):
        response = self.client.post(self.create_url(), {
            'title': 'Пожар в серверной',
            'description': 'Идёт дым из шкафа, всё критично, срочно помогите',
            'priority': 3,
            'status': 'Open',
            'email_address': '',
            'priority_auto': 'on',
        })
        self.assertEqual(response.status_code, 302)
        ticket = Ticket.objects.get(title='Пожар в серверной')
        self.assertEqual(ticket.priority, 1)
        self.assertTrue(ticket.priority_auto)

    def test_neutral_text_gets_default(self):
        self.client.post(self.create_url(), {
            'title': 'Вопрос о порядке работы',
            'description': 'Подскажите, как оформить отпуск',
            'priority': 3,
            'status': 'Open',
            'email_address': '',
            'priority_auto': 'on',
        })
        ticket = Ticket.objects.get(title='Вопрос о порядке работы')
        self.assertEqual(ticket.priority, 3)
        self.assertTrue(ticket.priority_auto)

    def test_manual_priority_when_auto_unchecked(self):
        self.client.post(self.create_url(), {
            'title': 'Пожар в серверной',
            'description': 'Дым из шкафа',
            'priority': 5,
            'status': 'Open',
            'email_address': '',
        })
        ticket = Ticket.objects.get(title='Пожар в серверной')
        self.assertEqual(ticket.priority, 5)
        self.assertFalse(ticket.priority_auto)

    def test_suggest_endpoint(self):
        response = self.client.get(
            reverse('priority_suggest_url'), {'text': 'Сервер не отвечает'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['priority'], 1)


# ---------------------------------------------------------------------------
# База знаний
# ---------------------------------------------------------------------------


class KnowledgeBaseTest(TestCase):

    def test_list_renders_seed_articles(self):
        response = self.client.get(reverse('kb_list_url'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Принтер не печатает')

    def test_search(self):
        response = self.client.get(reverse('kb_list_url'),
                                   {'search': 'принтер'})
        titles = [a.title for a in response.context['articles'].object_list]
        self.assertIn('Принтер не печатает', titles)

    def test_detail_increments_views(self):
        article = KnowledgeArticle.objects.filter(
            title='Принтер не печатает').first()
        before = article.views
        response = self.client.get(article.get_absolute_url())
        self.assertEqual(response.status_code, 200)
        article.refresh_from_db()
        self.assertEqual(article.views, before + 1)

    def test_useful_button(self):
        article = KnowledgeArticle.objects.filter(
            title='Принтер не печатает').first()
        before = article.useful_count
        response = self.client.post(
            reverse('kb_useful_url', kwargs={'slug': article.slug}))
        self.assertEqual(response.status_code, 302)
        article.refresh_from_db()
        self.assertEqual(article.useful_count, before + 1)

    def test_ticket_detail_shows_related_articles(self):
        ticket = Ticket.objects.create(
            title='Принтер не печатает',
            description='Картридж кончился, не печатает документы')
        response = self.client.get(ticket.get_absolute_url())
        related = response.context['related_articles']
        titles = [article.title for article, _ in related]
        self.assertIn('Принтер не печатает', titles)

    def test_article_suggestions_endpoint(self):
        response = self.client.get(
            reverse('article_suggestions_url'),
            {'text': 'не работает принтер'})
        self.assertEqual(response.status_code, 200)
        articles = response.json()['articles']
        self.assertTrue(articles)
        self.assertEqual(articles[0]['title'], 'Принтер не печатает')

    def test_articles_api(self):
        response = self.client.get('/api/articles/')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['count'], KnowledgeArticle.objects.count())


# ---------------------------------------------------------------------------
# Прочие улучшения
# ---------------------------------------------------------------------------


class HealthCheckTest(TestCase):

    def test_health_endpoint(self):
        response = self.client.get(reverse('health_url'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['status'], 'ok')


class CannedResponseTest(TestCase):

    def test_canned_responses_available_on_detail(self):
        ticket = Ticket.objects.create(title='Тикет', description='Описание')
        response = self.client.get(ticket.get_absolute_url())
        self.assertEqual(len(response.context['canned_responses']), 5)

    def test_admin_pages_for_new_models(self):
        admin = User.objects.create_superuser('root2', 'r2@example.com',
                                              'testpass123')
        self.client.force_login(admin)
        self.assertEqual(
            self.client.get('/admin/engine/knowledgearticle/').status_code, 200)
        self.assertEqual(
            self.client.get('/admin/engine/cannedresponse/').status_code, 200)


# ---------------------------------------------------------------------------
# Админка
# ---------------------------------------------------------------------------


class AdminTest(TestCase):

    def setUp(self):
        self.admin = User.objects.create_superuser(
            'root', 'root@example.com', 'testpass123')
        self.ticket = Ticket.objects.create(title='Админ-тикет',
                                            description='Описание')

    def login(self):
        self.client.force_login(self.admin)

    def test_dashboard_renders_with_stats(self):
        self.login()
        response = self.client.get('/admin/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Service Desk')
        self.assertContains(response, 'Всего тикетов')
        self.assertContains(response, 'Среднее время решения')

    def test_changelist_renders_with_sla_column(self):
        self.login()
        response = self.client.get('/admin/engine/ticket/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Админ-тикет')
        self.assertContains(response, 'SLA-дедлайн')

    def test_overdue_filter_renders(self):
        self.login()
        response = self.client.get('/admin/engine/ticket/?sla=overdue')
        self.assertEqual(response.status_code, 200)

    def test_ticket_change_form_renders(self):
        self.login()
        response = self.client.get(
            f'/admin/engine/ticket/{self.ticket.pk}/change/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Админ-тикет')

    def test_bulk_close_action(self):
        self.login()
        response = self.client.post('/admin/engine/ticket/', {
            'action': 'close_selected',
            'select_across': '1',
            'index': '0',
            '_selected_action': [str(self.ticket.pk)],
        })
        self.assertEqual(response.status_code, 302)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, 'Closed')

    def test_bulk_assign_to_me(self):
        self.login()
        self.client.post('/admin/engine/ticket/', {
            'action': 'assign_to_me',
            'select_across': '1',
            'index': '0',
            '_selected_action': [str(self.ticket.pk)],
        })
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.assigned_to, self.admin)

    def test_user_admin_renders(self):
        self.login()
        response = self.client.get('/admin/auth/user/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'root')

    def test_category_admin_renders(self):
        Category.objects.get_or_create(name='Оборудование')
        self.login()
        response = self.client.get('/admin/engine/category/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Оборудование')

    def test_anonymous_redirected_to_login(self):
        response = self.client.get('/admin/')
        self.assertEqual(response.status_code, 302)
        self.assertIn('/admin/login/', response['Location'])


# ---------------------------------------------------------------------------
# Личный кабинет, уведомления, оценки
# ---------------------------------------------------------------------------


class ProfileTest(TestCase):

    def setUp(self):
        self.user = User.objects.create_user('client', password='testpass123')

    def test_profile_requires_login(self):
        response = self.client.get(reverse('profile_url'))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('login'), response['Location'])

    def test_profile_renders_stats(self):
        Ticket.objects.create(title='Мой тикет', description='описание',
                              created_by=self.user)
        self.client.force_login(self.user)
        response = self.client.get(reverse('profile_url'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['created_count'], 1)
        self.assertContains(response, 'client')

    def test_old_profile_url_redirects(self):
        # Старый /accounts/profile/ ведёт на страницу кабинета.
        self.client.force_login(self.user)
        response = self.client.get('/accounts/profile/')
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('profile_url'), response['Location'])


class NotificationFlowTest(TestCase):

    def setUp(self):
        self.author = User.objects.create_user('client', password='testpass123')
        self.helper = User.objects.create_user(
            'helper', password='testpass123', is_staff=True)
        self.ticket = Ticket.objects.create(
            title='Тикет', description='описание', created_by=self.author)

    def test_assign_notifies_assignee(self):
        other_helper = User.objects.create_user(
            'helper2', password='testpass123', is_staff=True)
        self.client.force_login(self.helper)
        self.client.post(
            reverse('ticket_assign_url', kwargs={'slug': self.ticket.slug}),
            {'assigned_to': other_helper.username})
        self.assertTrue(Notification.objects.filter(
            user=other_helper, kind='assigned', ticket=self.ticket).exists())

    def test_assign_to_self_does_not_notify(self):
        self.client.force_login(self.helper)
        self.client.post(
            reverse('ticket_assign_url', kwargs={'slug': self.ticket.slug}),
            {'assigned_to': self.helper.username})
        # Исполнитель совпадает с назначившим — уведомления нет.
        self.assertFalse(Notification.objects.filter(
            user=self.helper, kind='assigned').exists())

    def test_comment_notifies_author(self):
        self.client.force_login(self.helper)
        self.client.post(
            reverse('ticket_comment_url', kwargs={'slug': self.ticket.slug}),
            {'Resolve': 'Ответ поддержки'})
        self.assertTrue(Notification.objects.filter(
            user=self.author, kind='comment', ticket=self.ticket).exists())

    def test_resolve_notifies_author(self):
        self.client.force_login(self.helper)
        self.client.post(
            reverse('ticket_resolute_url', kwargs={'slug': self.ticket.slug}),
            {'resolution': 'Сделано'})
        self.assertTrue(Notification.objects.filter(
            user=self.author, kind='resolved', ticket=self.ticket).exists())

    def test_notification_list_and_mark_read(self):
        Notification.objects.create(user=self.author, kind='comment',
                                    ticket=self.ticket, text='Текст')
        self.client.force_login(self.author)
        response = self.client.get(reverse('notification_list_url'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Текст')
        # Отмечаем все прочитанными.
        self.client.post(reverse('notification_list_url'))
        self.assertEqual(
            Notification.objects.filter(user=self.author, is_read=False).count(),
            0)


class TicketRatingTest(TestCase):

    def setUp(self):
        self.author = User.objects.create_user('client', password='testpass123')
        self.helper = User.objects.create_user(
            'helper', password='testpass123', is_staff=True)
        self.ticket = Ticket.objects.create(
            title='Тикет', description='описание', created_by=self.author,
            status='Closed')

    def test_rate_closed_ticket(self):
        self.client.force_login(self.author)
        self.client.post(
            reverse('ticket_rate_url', kwargs={'slug': self.ticket.slug}),
            {'stars': 5, 'comment': 'Всё супер'})
        rating = TicketRating.objects.get(ticket=self.ticket, user=self.author)
        self.assertEqual(rating.stars, 5)

    def test_cannot_rate_open_ticket(self):
        self.ticket.status = 'Open'
        self.ticket.save()
        self.client.force_login(self.author)
        self.client.post(
            reverse('ticket_rate_url', kwargs={'slug': self.ticket.slug}),
            {'stars': 5})
        self.assertFalse(TicketRating.objects.filter(ticket=self.ticket).exists())

    def test_rerate_replaces(self):
        self.client.force_login(self.author)
        url = reverse('ticket_rate_url', kwargs={'slug': self.ticket.slug})
        self.client.post(url, {'stars': 3})
        self.client.post(url, {'stars': 5})
        self.assertEqual(TicketRating.objects.filter(ticket=self.ticket).count(), 1)
        self.assertEqual(TicketRating.objects.get(ticket=self.ticket).stars, 5)

    def test_invalid_stars_rejected(self):
        self.client.force_login(self.author)
        self.client.post(
            reverse('ticket_rate_url', kwargs={'slug': self.ticket.slug}),
            {'stars': 99})
        self.assertFalse(TicketRating.objects.filter(ticket=self.ticket).exists())

    def test_detail_shows_rating_form(self):
        self.client.force_login(self.author)
        response = self.client.get(self.ticket.get_absolute_url())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Оценка работы поддержки')


class SlaDigestCommandTest(TestCase):

    def _make_overdue(self):
        # Тикет с просроченным дедлайном: приоритет 1, создан давно.
        ticket = Ticket.objects.create(title='Авария', description='...',
                                       priority=1)
        Ticket.objects.filter(pk=ticket.pk).update(
            created=timezone.now() - datetime.timedelta(days=2))
        return ticket

    def test_dry_run_prints_summary(self):
        self._make_overdue()
        out = StringIO()
        call_command('send_sla_digest', '--dry-run', stdout=out)
        self.assertIn('Просрочен SLA: 1', out.getvalue())

    def test_sends_email_to_support(self):
        User.objects.create_user(
            'support', 'support@example.com', 'testpass123', is_staff=True)
        self._make_overdue()
        out = StringIO()
        call_command('send_sla_digest', stdout=out)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn('support@example.com', mail.outbox[0].to)


# ---------------------------------------------------------------------------
# Рабочий стол поддержки
# ---------------------------------------------------------------------------


class SupportDashboardTest(TestCase):

    def setUp(self):
        self.support = User.objects.create_user(
            'support', password='testpass123', is_staff=True)
        self.client_user = User.objects.create_user(
            'client', password='testpass123')
        self.url = reverse('support_dashboard_url')

    def test_support_user_sees_dashboard(self):
        self.client.force_login(self.support)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Рабочий стол поддержки')

    def test_regular_user_redirected(self):
        self.client.force_login(self.client_user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('ticket_list_open_url'), response['Location'])

    def test_sections_filled(self):
        overdue = Ticket.objects.create(
            title='Авария', description='...', priority=1,
            created_by=self.client_user)
        Ticket.objects.filter(pk=overdue.pk).update(
            created=timezone.now() - datetime.timedelta(days=2))
        mine = Ticket.objects.create(
            title='Мой тикет', description='...',
            assigned_to=self.support, created_by=self.client_user)
        waiting = Ticket.objects.create(
            title='Ждёт ответа', description='...',
            created_by=self.client_user)
        UpdatedTicket.objects.create(ticket=waiting, author=self.client_user,
                                     Resolve='Ответьте, пожалуйста')
        answered = Ticket.objects.create(
            title='Ответили', description='...',
            created_by=self.client_user)
        UpdatedTicket.objects.create(ticket=answered, author=self.support,
                                     Resolve='Уже делаем')

        self.client.force_login(self.support)
        response = self.client.get(self.url)
        self.assertIn(overdue, response.context['overdue'])
        self.assertIn(mine, response.context['my_tasks'])
        self.assertIn(waiting, response.context['awaiting_reply'])
        self.assertNotIn(answered, response.context['awaiting_reply'])


# ---------------------------------------------------------------------------
# Telegram-уведомления
# ---------------------------------------------------------------------------


class TelegramNotificationTest(TestCase):

    def setUp(self):
        self.author = User.objects.create_user('client', password='testpass123')
        self.helper = User.objects.create_user(
            'helper', password='testpass123', is_staff=True)

    def _fake_urlopen(self):
        """MagicMock для urlopen: возвращает {"ok": true}."""
        from unittest import mock  # noqa: PLC0415
        fake_response = mock.MagicMock()
        fake_response.read.return_value = b'{"ok": true}'
        patched = mock.patch('engine.telegram.urlopen')
        mocked = patched.start()
        self.addCleanup(patched.stop)
        mocked.return_value.__enter__.return_value = fake_response
        return mocked

    @override_settings(TELEGRAM_BOT_TOKEN='', TELEGRAM_SUPPORT_CHAT_ID='')
    def test_disabled_without_token(self):
        mocked = self._fake_urlopen()
        self.client.force_login(self.author)
        self.client.post(reverse('ticket_create_url'), {
            'title': 'Тикет', 'description': 'описание',
            'priority': 3, 'status': 'Open', 'email_address': '',
        })
        mocked.assert_not_called()

    @override_settings(TELEGRAM_BOT_TOKEN='token123',
                       TELEGRAM_SUPPORT_CHAT_ID='555')
    def test_new_ticket_notifies_support_chat(self):
        mocked = self._fake_urlopen()
        self.client.force_login(self.author)
        self.client.post(reverse('ticket_create_url'), {
            'title': 'Срочная заявка',
            'description': 'описание',
            'priority': 3,
            'status': 'Open',
            'email_address': '',
        })
        mocked.assert_called_once()
        sent_data = urllib.parse.parse_qs(
            mocked.call_args.kwargs['data'].decode())
        self.assertEqual(sent_data['chat_id'], ['555'])
        self.assertIn('Срочная заявка', sent_data['text'][0])

    @override_settings(TELEGRAM_BOT_TOKEN='token123')
    def test_resolve_notifies_author_with_chat_id(self):
        UserSettings.objects.create(user=self.author, telegram_chat_id='777')
        mocked = self._fake_urlopen()
        ticket = Ticket.objects.create(title='Тикет', description='описание',
                                       created_by=self.author)
        self.client.force_login(self.helper)
        self.client.post(
            reverse('ticket_resolute_url', kwargs={'slug': ticket.slug}),
            {'resolution': 'Готово'})
        mocked.assert_called_once()
        sent_data = urllib.parse.parse_qs(
            mocked.call_args.kwargs['data'].decode())
        self.assertEqual(sent_data['chat_id'], ['777'])
        self.assertIn('решена', sent_data['text'][0])

    def test_profile_saves_telegram_chat_id(self):
        self.client.force_login(self.author)
        self.client.post(reverse('profile_url'),
                         {'telegram_chat_id': '999'})
        settings_obj = UserSettings.objects.get(user=self.author)
        self.assertEqual(settings_obj.telegram_chat_id, '999')


# ---------------------------------------------------------------------------
# Графики на странице статистики
# ---------------------------------------------------------------------------


class StatsChartsTest(TestCase):

    def test_stats_page_contains_charts(self):
        Category.objects.get_or_create(name='Оборудование')
        response = self.client.get(reverse('ticket_stats_url'))
        self.assertEqual(response.status_code, 200)
        charts = response.context['charts_data']
        self.assertEqual(len(charts['daily']), 14)
        self.assertEqual(len(charts['status']), 3)
        self.assertContains(response, 'chart-daily')
        self.assertContains(response, 'vendor/chartjs/chart.umd.min.js')
