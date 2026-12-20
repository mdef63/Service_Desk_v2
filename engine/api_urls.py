from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import api

router = DefaultRouter()
router.register(r'tickets', api.TicketViewSet, basename='ticket')
router.register(r'categories', api.CategoryViewSet, basename='category')
router.register(r'comments', api.CommentViewSet, basename='comment')
router.register(r'articles', api.ArticleViewSet, basename='article')

urlpatterns = [
    path('', include(router.urls)),
]
