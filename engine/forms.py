# -*- coding: utf-8 -*-

from django import forms

from .models import *


class TicketForm(forms.ModelForm):

    class Meta:
        model = Ticket
        fields = ['title', 'description', 'priority', 'email_address', 'status']
        widgets = {
            'title': forms.TextInput(attrs={'class': 'form-control'}),
            'description': forms.Textarea(attrs={'class': 'form-control'}),
            'email_address': forms.TextInput(attrs={'class': 'form-control'}),
            'priority': forms.Select(attrs={'class': 'form-control'}),
            'status': forms.Select(attrs={'class': 'form-control'}),
        }


class UpdatedTicketForm(forms.ModelForm):

    class Meta:
        model = UpdatedTicket
        fields = ['Resolve']
        widgets = {
            'Resolve': forms.Textarea(attrs={'class': 'form-control'}),
        }


class TicketForm2(forms.ModelForm):

    class Meta:
        model = Ticket
        fields = ['resolution']
        widgets = {
            'resolution': forms.Textarea(attrs={'class': 'form-control'}),
        }
