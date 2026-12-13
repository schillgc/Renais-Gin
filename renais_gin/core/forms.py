from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.utils import timezone

from .models import Bottle, CommunityCircle, GinTastingLog, KarmaPledge, UserPDFDocument


class BottleRegistrationForm(forms.Form):
    bottle_id = forms.CharField(
        max_length=100,
        strip=True,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Enter the unique bottle ID',
        }),
    )

    def clean_bottle_id(self):
        bottle_id = self.cleaned_data['bottle_id']
        if Bottle.objects.filter(bottle_id=bottle_id, registered=True).exists():
            raise forms.ValidationError('This bottle has already been registered.')
        return bottle_id


class PledgeSubmissionForm(forms.ModelForm):
    ai_consent = forms.BooleanField(
        required=False,
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )

    class Meta:
        model = KarmaPledge
        fields = ['pledge_text', 'impact_plan']
        widgets = {
            'pledge_text': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 4,
                'maxlength': 2000,
                'data-max-length': '2000',
            }),
            'impact_plan': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'maxlength': 4000,
            }),
        }

    def clean(self):
        cleaned = super().clean()
        pledge_text = (cleaned.get('pledge_text') or '').strip()
        impact_plan = (cleaned.get('impact_plan') or '').strip()

        if len(pledge_text) < 20:
            self.add_error('pledge_text', 'Describe your pledge in at least 20 characters.')
        elif len(pledge_text) > 2000:
            self.add_error('pledge_text', 'Pledge must contain no more than 2,000 characters.')

        if len(impact_plan) < 20:
            self.add_error('impact_plan', 'Describe your impact plan in at least 20 characters.')
        elif len(impact_plan) > 4000:
            self.add_error('impact_plan', 'Impact plan must contain no more than 4,000 characters.')

        cleaned['pledge_text'] = pledge_text
        cleaned['impact_plan'] = impact_plan
        return cleaned


class PledgeCoachForm(forms.Form):
    pledge_text = forms.CharField(
        max_length=2000,
        required=False,
        strip=True,
    )
    impact_plan = forms.CharField(
        max_length=4000,
        required=False,
        strip=True,
    )
    consent = forms.BooleanField(required=True)

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("pledge_text") and not cleaned.get("impact_plan"):
            raise forms.ValidationError(
                "Enter a pledge or impact plan before requesting feedback."
            )
        return cleaned


class CommunityCircleForm(forms.ModelForm):
    class Meta:
        model = CommunityCircle
        fields = ['name', 'location', 'description']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'location': forms.TextInput(attrs={'class': 'form-control'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 4}),
        }


class PDFUploadForm(forms.ModelForm):
    class Meta:
        model = UserPDFDocument
        fields = ['title', 'description', 'pdf_file']
        widgets = {
            'title': forms.TextInput(attrs={'class': 'form-control'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'pdf_file': forms.FileInput(attrs={'class': 'form-control', 'accept': '.pdf'}),
        }

    def clean_pdf_file(self):
        pdf_file = self.cleaned_data.get('pdf_file')
        if pdf_file:
            if pdf_file.size > 10 * 1024 * 1024:
                raise forms.ValidationError("File size must be under 10MB.")

            if not pdf_file.name.lower().endswith('.pdf'):
                raise forms.ValidationError("Only PDF files are allowed.")

            header = pdf_file.read(5)
            pdf_file.seek(0)
            if header != b'%PDF-':
                raise forms.ValidationError("The uploaded file is not a valid PDF.")

        return pdf_file


class SignupForm(UserCreationForm):
    """Keep Django's native password widgets while applying the site form style."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.setdefault("class", "form-control")


class GinTastingLogForm(forms.ModelForm):
    class Meta:
        model = GinTastingLog
        fields = (
            "rating",
            "tasting_notes",
            "tonic",
            "garnish",
            "favorite_serve",
            "tasted_on",
            "share_rating",
        )
        widgets = {
            "rating": forms.NumberInput(attrs={
                "class": "form-control",
                "min": "0",
                "max": "5",
                "step": "0.5",
                "placeholder": "0–5",
            }),
            "tasting_notes": forms.Textarea(attrs={
                "class": "form-control",
                "rows": 3,
                "maxlength": 1000,
                "placeholder": "What stood out in the glass?",
            }),
            "tonic": forms.TextInput(attrs={"class": "form-control", "placeholder": "Tonic or mixer"}),
            "garnish": forms.TextInput(attrs={"class": "form-control", "placeholder": "Garnish"}),
            "favorite_serve": forms.TextInput(attrs={"class": "form-control", "placeholder": "G&T, Martini, or another serve"}),
            "tasted_on": forms.DateInput(attrs={"class": "form-control", "type": "date"}),
            "share_rating": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }
        labels = {
            "rating": "Your rating (optional, out of 5)",
            "tasting_notes": "Private tasting notes",
            "favorite_serve": "Favorite serve",
            "share_rating": "Include only this rating in the anonymous community average",
        }
        help_texts = {
            "share_rating": "Your notes, username, and serve details are never shared.",
        }

    def clean_rating(self):
        rating = self.cleaned_data.get("rating")
        if rating is not None and rating * 2 != (rating * 2).to_integral_value():
            raise forms.ValidationError("Choose a whole or half-star rating.")
        return rating

    def clean_tasted_on(self):
        tasted_on = self.cleaned_data["tasted_on"]
        if tasted_on > timezone.localdate():
            raise forms.ValidationError("A tasting date cannot be in the future.")
        return tasted_on
