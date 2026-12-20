#!/bin/sh
set -e

echo "Применяю миграции..."
python manage.py migrate --noinput

echo "Запускаю gunicorn..."
exec gunicorn service_desk.wsgi:application \
    --bind 0.0.0.0:8000 \
    --workers "${WEB_CONCURRENCY:-2}" \
    --timeout 60
