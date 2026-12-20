# Создание группы «Support» — сотрудники поддержки видят и могут
# редактировать/закрывать все тикеты, назначать исполнителей.

from django.db import migrations


def create_support_group(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    Group.objects.get_or_create(name='Support')


def remove_support_group(apps, schema_editor):
    Group = apps.get_model('auth', 'Group')
    Group.objects.filter(name='Support').delete()


class Migration(migrations.Migration):

    dependencies = [
        ('engine', '0002_category_historicalticket_totpcredential_and_more'),
        ('auth', '0012_alter_user_first_name_max_length'),
    ]

    operations = [
        migrations.RunPython(create_support_group, remove_support_group),
    ]
