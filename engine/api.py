"""REST API тикетов на DRF.

Базовый адрес: /api/

- GET  /api/tickets/           — список (публичный, фильтры/поиск/сортировка)
- POST /api/tickets/           — создание (требуется вход)
- GET  /api/tickets/<id>/      — карточка тикета
- PUT/PATCH /api/tickets/<id>/ — изменение (staff)
- DELETE /api/tickets/<id>/    — удаление (staff)
- GET  /api/categories/        — список категорий

Пример создания тикета::

    POST /api/tickets/
    {"title": "Не работает проектор", "description": "...", "priority": 2}
"""

from rest_framework import permissions, viewsets
from rest_framework.filters import OrderingFilter, SearchFilter
from rest_framework.renderers import BrowsableAPIRenderer, JSONRenderer

from .models import Category, KnowledgeArticle, Ticket, UpdatedTicket
from .serializers import (
    ArticleSerializer,
    CategorySerializer,
    CommentSerializer,
    TicketSerializer,
)


class IsStaffOrReadOnly(permissions.BasePermission):
    """Чтение — всем, изменение — сотрудникам."""

    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return True
        return request.user.is_authenticated and request.user.is_staff

    def has_object_permission(self, request, view, obj):
        return self.has_permission(request, view)


class TicketViewSet(viewsets.ModelViewSet):
    queryset = (Ticket.objects
                .select_related('created_by', 'assigned_to', 'category')
                .prefetch_related('attachments', 'comments'))
    serializer_class = TicketSerializer
    renderer_classes = [JSONRenderer, BrowsableAPIRenderer]
    filter_backends = [SearchFilter, OrderingFilter]
    search_fields = ['title', 'description']
    ordering_fields = ['created', 'modified', 'priority', 'title']
    ordering = ['-created']
    permission_classes = [IsStaffOrReadOnly]

    def get_queryset(self):
        queryset = super().get_queryset()
        status = self.request.query_params.get('status')
        if status in dict(Ticket._meta.get_field('status').choices):
            queryset = queryset.filter(status=status)
        priority = self.request.query_params.get('priority')
        if priority and priority.isdigit():
            queryset = queryset.filter(priority=int(priority))
        category = self.request.query_params.get('category')
        if category and category.isdigit():
            queryset = queryset.filter(category_id=int(category))
        return queryset

    def perform_create(self, serializer):
        user = self.request.user
        serializer.save(created_by=user if user.is_authenticated else None)


class CategoryViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Category.objects.all()
    serializer_class = CategorySerializer
    permission_classes = [permissions.AllowAny]


class CommentViewSet(viewsets.ModelViewSet):
    """Комментарии: чтение всем, создание — авторизованным, правка — staff."""

    queryset = UpdatedTicket.objects.select_related('ticket', 'author')
    serializer_class = CommentSerializer
    permission_classes = [IsStaffOrReadOnly]

    def perform_create(self, serializer):
        serializer.save(author=self.request.user)


class ArticleViewSet(viewsets.ReadOnlyModelViewSet):
    """Статьи базы знаний: только чтение, поиск по тексту."""

    queryset = (KnowledgeArticle.objects
                .filter(published=True)
                .select_related('category'))
    serializer_class = ArticleSerializer
    permission_classes = [permissions.AllowAny]
    filter_backends = [SearchFilter, OrderingFilter]
    search_fields = ['title', 'summary', 'content', 'keywords']
    ordering_fields = ['title', 'created', 'modified', 'views', 'useful_count']
    ordering = ['title']
