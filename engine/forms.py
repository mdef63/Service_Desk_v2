
from django import forms
from django.contrib.auth.models import User

from .models import Ticket, UpdatedTicket


class TicketForm(forms.ModelForm):
    """Форма создания/редактирования тикета."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Исполнителем может быть только сотрудник поддержки.
        support_users = (
            User.objects.filter(is_staff=True)
            | User.objects.filter(groups__name='Support')
        ).distinct()
        self.fields['assigned_to'].queryset = support_users

    class Meta:
        model = Ticket
        fields = ['title', 'description', 'priority', 'email_address',
                  'status', 'category', 'assigned_to']
        widgets = {
            'title': forms.TextInput(attrs={'class': 'form-control'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 6}),
            'email_address': forms.TextInput(attrs={'class': 'form-control'}),
            'priority': forms.Select(attrs={'class': 'form-control'}),
            'status': forms.Select(attrs={'class': 'form-control'}),
            'category': forms.Select(attrs={'class': 'form-control'}),
            'assigned_to': forms.Select(attrs={'class': 'form-control'}),
        }


class UpdatedTicketForm(forms.ModelForm):
    """Комментарий к тикету."""

    class Meta:
        model = UpdatedTicket
        fields = ['Resolve']
        widgets = {
            'Resolve': forms.Textarea(
                attrs={'class': 'form-control', 'rows': 3,
                       'placeholder': 'Напишите комментарий...'}),
        }
        labels = {'Resolve': ''}


class TicketForm2(forms.ModelForm):
    """Форма решения тикета."""

    class Meta:
        model = Ticket
        fields = ['resolution']
        widgets = {
            'resolution': forms.Textarea(
                attrs={'class': 'form-control', 'rows': 5,
                       'placeholder': 'Описание решения...'}),
        }
