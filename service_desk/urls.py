"""Service Desk URL Configuration

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
"""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib.auth.forms import UserCreationForm
from django.urls import include, path, reverse_lazy
from django.views.generic import CreateView, RedirectView

from engine.admin import admin_site
from engine.auth_views import (
    RateLimitedLoginView,
    two_factor_disable,
    two_factor_setup,
    two_factor_verify,
)
from engine.views import health
from service_desk.views import redirect_block

urlpatterns = [
    path('', redirect_block),  ###ЭТО КОСТЫЛЬ НЕ ТРОГАТЬ!!!!!
    # Точка health-check для мониторинга (стучится в /health/).
    path('health/', health, name='health_url'),
    # Админка Service Desk: брендинг, дашборд, расширенные списки.
    path('admin/', admin_site.urls),
    # Встроенная аутентификация Django: вход, выход, сброс пароля.
    # Вход заменяем на версию с ограничением попыток и поддержкой 2FA.
    path('accounts/login/', RateLimitedLoginView.as_view(), name='login'),
    path('accounts/2fa/', two_factor_verify, name='two_factor_verify'),
    path('accounts/2fa/setup/', two_factor_setup, name='two_factor_setup'),
    path('accounts/2fa/disable/', two_factor_disable, name='two_factor_disable'),
    # Старый адрес профиля (значение по умолчанию в Django) ведёт
    # на страницу личного кабинета.
    path('accounts/profile/',
         RedirectView.as_view(pattern_name='profile_url', permanent=False)),
    path('accounts/', include('django.contrib.auth.urls')),
    path('signup/', CreateView.as_view(
        template_name='ServiceDesk/signup.html',
        form_class=UserCreationForm,
        success_url=reverse_lazy('login'),
    ), name='signup_url'),
    # REST API
    path('api/', include('engine.api_urls')),
    # Старый префикс (с опечаткой) + новый корректный.
    # Порядок важен: Django reverse() отдаёт последний совпадающий include,
    # поэтому service_desk/ стоит вторым — все новые ссылки будут с ним.
    path('servise_desk/', include('engine.urls')),
    path('service_desk/', include('engine.urls')),
]

if settings.DEBUG:
    # Раздача вложений к тикетам на время разработки.
    urlpatterns += static(settings.MEDIA_URL,
                          document_root=settings.MEDIA_ROOT)
