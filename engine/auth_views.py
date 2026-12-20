"""Аутентификация: вход с ограничением попыток и двухфакторная аутентификация."""

import base64
import io

import pyotp
import qrcode
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login as auth_login
from django.contrib.auth.models import User
from django.contrib.auth.views import LoginView
from django.core.cache import cache
from django.shortcuts import redirect, render

from .models import TotpCredential

# Код подтверждения, хранимый в сессии между вводом пароля и 2FA.
TWOFA_SESSION_KEY = '2fa_pending_user_id'

CACHE_KEY_PREFIX = 'login_attempts:'


def _client_ip(request):
    forwarded = request.META.get('HTTP_X_FORWARDED_FOR', '')
    if forwarded:
        return forwarded.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR', 'unknown')


class RateLimitedLoginView(LoginView):
    """Вход с защитой от перебора: не более N попыток за минуту с одного IP.

    Если у пользователя включена 2FA, после верного пароля он
    перенаправляется на страницу ввода TOTP-кода.
    """

    template_name = 'registration/login.html'
    redirect_authenticated_user = True

    def _attempts_key(self):
        return CACHE_KEY_PREFIX + _client_ip(self.request)

    def _is_limited(self):
        count = settings.LOGIN_RATELIMIT_COUNT
        return cache.get(self._attempts_key(), 0) >= count

    def post(self, request, *args, **kwargs):
        if self._is_limited():
            messages.error(
                request,
                'Слишком много попыток входа. Подождите минуту и попробуйте снова.')
            return render(request, self.template_name,
                          context=self.get_context_data())
        return super().post(request, *args, **kwargs)

    def form_invalid(self, form):
        # Считаем неудачную попытку для rate limiting.
        window = settings.LOGIN_RATELIMIT_WINDOW_MINUTES * 60
        cache.set(self._attempts_key(),
                  cache.get(self._attempts_key(), 0) + 1, window)
        return super().form_invalid(form)

    def form_valid(self, form):
        user = form.get_user()
        # Успешный вход сбрасывает счётчик попыток.
        cache.delete(self._attempts_key())
        if hasattr(user, 'totp_credential'):
            # Пароль верен, но нужна вторая стадия (TOTP) — не логиним сразу.
            self.request.session[TWOFA_SESSION_KEY] = user.id
            return redirect('two_factor_verify')
        return super().form_valid(form)


def two_factor_verify(request):
    """Ввод TOTP-кода после проверки пароля."""
    user_id = request.session.get(TWOFA_SESSION_KEY)
    if not user_id:
        return redirect('login')

    user = User.objects.filter(pk=user_id).first()
    if user is None:
        request.session.flush()
        return redirect('login')

    credential = getattr(user, 'totp_credential', None)
    if credential is None:
        # Секрет успели удалить — просто логиним.
        request.session.pop(TWOFA_SESSION_KEY, None)
        auth_login(request, user)
        return redirect('ticket_list_open_url')

    if request.method == 'POST':
        code = request.POST.get('code', '').strip()
        totp = pyotp.TOTP(credential.secret)
        if totp.verify(code, valid_window=1):
            request.session.pop(TWOFA_SESSION_KEY, None)
            auth_login(request, user)
            messages.success(request, 'Двухфакторная аутентификация пройдена.')
            return redirect(request.GET.get('next') or 'ticket_list_open_url')
        messages.error(request, 'Неверный код. Попробуйте ещё раз.')

    return render(request, 'registration/two_factor_verify.html',
                  context={'username': user.username})


def two_factor_setup(request):
    """Подключение 2FA: QR-код для приложения-аутентификатора."""
    if not request.user.is_authenticated:
        return redirect('login')

    credential = getattr(request.user, 'totp_credential', None)

    if request.method == 'POST':
        if credential is None:
            messages.error(request, 'Сначала отсканируйте QR-код.')
            return render(request, 'registration/two_factor_setup.html',
                          context={'credential': None})
        code = request.POST.get('code', '').strip()
        totp = pyotp.TOTP(credential.secret)
        if totp.verify(code, valid_window=1):
            messages.success(request, 'Двухфакторная аутентификация включена.')
            return redirect('ticket_list_open_url')
        messages.error(request, 'Неверный код. Попробуйте ещё раз.')

    if credential is None:
        # Генерируем временный секрет (сохраняется только после подтверждения).
        secret = pyotp.random_base32()
        request.session['2fa_setup_secret'] = secret
        credential = TotpCredential(user=request.user, secret=secret)
    else:
        secret = credential.secret

    totp = pyotp.TOTP(secret)
    provisioning_uri = totp.provisioning_uri(
        name=request.user.username, issuer_name='Service Desk')

    qr = qrcode.make(provisioning_uri)
    buffer = io.BytesIO()
    qr.save(buffer, format='PNG')
    qr_base64 = base64.b64encode(buffer.getvalue()).decode('ascii')

    return render(request, 'registration/two_factor_setup.html', context={
        'credential': credential if credential.pk else None,
        'qr_base64': qr_base64,
        'secret': secret,
    })


def two_factor_disable(request):
    """Отключение 2FA для текущего пользователя."""
    if not request.user.is_authenticated:
        return redirect('login')

    if request.method == 'POST':
        credential = getattr(request.user, 'totp_credential', None)
        if credential:
            credential.delete()
            messages.success(request, 'Двухфакторная аутентификация отключена.')
        else:
            messages.info(request, '2FA не была включена.')
    return redirect('ticket_list_open_url')
