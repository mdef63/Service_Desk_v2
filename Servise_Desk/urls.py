"""Servise_Desk URL Configuration

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/3.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

from django.contrib import admin
from django.contrib.auth.forms import UserCreationForm
from django.urls import path
from django.urls import include
from django.urls import reverse_lazy
from django.views.generic import CreateView

from Servise_Desk.views import redirect_block

urlpatterns = [
    path('', redirect_block),  ###ЭТО КОСТЫЛЬ НЕ ТРОГАТЬ!!!!!
    path('admin/', admin.site.urls),
    # Встроенная аутентификация Django: вход, выход, сброс пароля
    path('accounts/', include('django.contrib.auth.urls')),
    path('signup/', CreateView.as_view(
        template_name='ServiceDesk/signup.html',
        form_class=UserCreationForm,
        success_url=reverse_lazy('login'),
    ), name='signup_url'),
    path('servise_desk/', include('engine.urls')),
]
