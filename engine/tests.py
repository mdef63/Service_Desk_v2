import datetime

from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Ticket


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
