from django import forms
from game.models import TIME_CONTROL_CHOICES
from .models import Tournament


class TournamentForm(forms.ModelForm):
    time_control = forms.ChoiceField(
        choices=TIME_CONTROL_CHOICES,
        initial="300:0",
        label="Tempo",
        widget=forms.Select(attrs={'class': 'uk-select'}),
    )
    max_players = forms.IntegerField(
        min_value=2,
        max_value=32,
        initial=8,
        label="Giocatori massimi",
        widget=forms.NumberInput(attrs={'min': '2', 'max': '32', 'class': 'uk-input'}),
    )

    class Meta:
        model = Tournament
        fields = ("name", "description", "max_players")
        widgets = {
            "name": forms.TextInput(attrs={'placeholder': 'nome del torneo', 'class': 'uk-input'}),
            "description": forms.Textarea(attrs={'rows': '3', 'placeholder': 'descrizione (facoltativa)', 'class': 'uk-textarea'}),
        }
        labels = {
            "name": "Nome torneo",
            "description": "Descrizione",
        }
