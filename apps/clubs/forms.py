from django import forms
from django.utils.translation import gettext_lazy as _

from .models import Club, Membership


class ClubForm(forms.ModelForm):
    class Meta:
        model = Club
        fields = ["name", "description", "category", "logo"]
        help_texts = {
            "name": "Name of the Club",
            "description": "Description of the Club",
            "category": "Category of the Club",
        }

    def clean_name(self) -> str:
        """Unique among active clubs (case-insensitive).

        The database constraint has a condition on deleted_at, which is not a form
        field, so Django skips it during form validation: check it here instead.
        """
        name = self.cleaned_data["name"].strip()
        taken = Club.objects.active().filter(name__iexact=name)
        if self.instance.pk:
            taken = taken.exclude(pk=self.instance.pk)
        if taken.exists():
            raise forms.ValidationError(_("A club with this name already exists."))
        return name


class MembershipRequestForm(forms.ModelForm):
    class Meta:
        model = Membership
        fields = []
