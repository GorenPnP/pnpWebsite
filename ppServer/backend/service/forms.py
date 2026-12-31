from django import forms
from django.apps import apps
from django.db import models

from crispy_forms.layout import Layout, Div, Field, Submit

from base.crispy_form_decorator import crispy


def get_model_list() -> list[models.Model]:
    return sorted([(f"{config_name}:{Model._meta.model_name}", f"{config_name}:{Model._meta.model_name}") for config_name, info in apps.app_configs.items() for Model in apps.get_app_config(config_name).get_models() if info.models])


def all_subclasses(base):
    found = set()
    for subclass in base.__subclasses__():
        if subclass not in found:
            found.add(subclass)
            found.update(all_subclasses(subclass))
    return found

def get_fieldtype_list() -> list[models.Field]:
    return sorted([(f.__name__, f.__name__) for f in all_subclasses(models.Field)])


@crispy(form_method="post")
class GlobalSearchForm(forms.Form):
    search_term = forms.CharField(required=True)
    exclude_models = forms.MultipleChoiceField(choices=get_model_list, required=False, widget=forms.CheckboxSelectMultiple())
    field_types = forms.MultipleChoiceField(choices=get_fieldtype_list, required=True, widget=forms.CheckboxSelectMultiple())

    def get_layout(self):
        return Layout(
            "search_term",
            Div(
                Field('exclude_models', wrapper_class='col-12 col-sm'),
                Field('field_types', wrapper_class='col-12 col-sm'),
            css_class='row mb-2 choice-fields'),
            Submit('submit', 'Suchen')
        )
