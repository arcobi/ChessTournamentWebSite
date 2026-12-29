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

    class Meta:
        model = Tournament
        fields = ("name", "description", "max_players")
        widgets = {
            "name": forms.TextInput(attrs={'placeholder': 'nome del torneo', 'class': 'uk-input'}),
            "description": forms.Textarea(attrs={'rows': '3', 'placeholder': 'descrizione (facoltativa)', 'class': 'uk-textarea'}),
            "max_players": forms.NumberInput(attrs={'min': '2', 'max': '32', 'class': 'uk-input'}),
        }
        labels = {
            "name": "Nome torneo",
            "description": "Descrizione",
            "max_players": "Giocatori massimi",
        }

    def clean_max_players(self):
        value = self.cleaned_data["max_players"]
        if value < 2 or value > 32:
            raise forms.ValidationError("Inserisci un numero di giocatori tra 2 e 32.")
        return value
