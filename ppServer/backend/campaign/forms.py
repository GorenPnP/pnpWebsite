from django import forms
from django.db.models import F, Q

from crispy_forms.layout import Layout, Div, Field
from base.crispy_form_decorator import crispy

from character.models.relshop import RelUpgrade
from shop.models import Upgrade


@crispy(form_tag=False)
class AuswertungForm(forms.Form):

    story = forms.CharField(label="Story", required=False)

    ep = forms.IntegerField(initial=0, min_value=0, label="EP", required=True)
    sp = forms.IntegerField(initial=0, min_value=0, label="SP", required=True)
    geld = forms.IntegerField(initial=0, min_value=0, label="Geld", required=True)
    prestige = forms.IntegerField(initial=0, min_value=0, label="Prestige", required=True)
    verzehr = forms.IntegerField(initial=0, min_value=0, label="Verzehr", required=True)

    def get_layout(self):
        return Layout(
            "story",
            Div(
                Field('ep', wrapper_class='col-12 col-sm'),
                Field('sp', wrapper_class='col-12 col-sm'),
                Field('geld', wrapper_class='col-12 col-sm'),
            css_class='row'),
            Div(
                Field('prestige', wrapper_class='col-12 col-sm'),
                Field('verzehr', wrapper_class='col-12 col-sm'),
            css_class='row'),
        )

@crispy(form_tag=False)
class LarpAuswertungForm(forms.Form):

    story = forms.CharField(label="Story", required=False)

    ap = forms.IntegerField(initial=0, min_value=0, label="AP", required=True)
    fp = forms.IntegerField(initial=0, min_value=0, label="FP", required=True)
    fg = forms.IntegerField(initial=0, min_value=0, label="FG", required=True)
    sp = forms.IntegerField(initial=0, min_value=0, label="SP", required=True)
    geld = forms.IntegerField(initial=0, min_value=0, label="Geld", required=True)
    larp_rang = forms.IntegerField(initial=0, min_value=0, label="LARP-Ränge", required=True)
    prestige = forms.IntegerField(initial=0, min_value=0, label="Prestige", required=True)
    verzehr = forms.IntegerField(initial=0, min_value=0, label="Verzehr", required=True)

    def get_layout(self):
        return Layout(
            "story",
            Div(
                Field('ap', wrapper_class='col-12 col-sm'),
                Field('fp', wrapper_class='col-12 col-sm'),
                Field('fg', wrapper_class='col-12 col-sm'),
            css_class='row'),
            Div(
                Field('sp', wrapper_class='col-12 col-sm'),
                Field('larp_rang', wrapper_class='col-12 col-sm'),
            css_class='row'),
            Div(
                Field('geld', wrapper_class='col-12 col-sm'),
            css_class='row'),
            Div(
                Field('prestige', wrapper_class='col-12 col-sm'),
                Field('verzehr', wrapper_class='col-12 col-sm'),
            css_class='row'),
        )


def get_RelUpgradeInLineForm(m: type[RelUpgrade]) -> forms.ModelForm:

    class Form(forms.ModelForm):
        class Meta:
            model = m
            fields = ["id", "points", "unlocked_upgrades"]

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)

            self.initial["points"] = 0
            self.fields["points"].widget.attrs.update({ 'class': 'form-control', 'style': 'max-width: 9ch' })

            # limit choices of unlocked_upgrades to unlockable for type[BaseShop] or instance if available
            ShopModel = m.item.field.related_model
            qs = Upgrade.objects.values_list("pk", "name")

            if hasattr(self, "instance"):
                qs = qs.filter(Q(**{ShopModel._meta.model_name: self.instance.item}) & Q(**{f"{ShopModel._meta.model_name}__possible_upgrades": F("pk")}) & Q(achievement_unlock=True))
            else:
                qs = qs.filter(Q(**{f"{ShopModel._meta.model_name}__possible_upgrades": F("pk")}) & Q(achievement_unlock=True))

            self.fields["unlocked_upgrades"].widget = forms.CheckboxSelectMultiple(attrs=self.fields["unlocked_upgrades"].widget.attrs, choices=qs)

    return Form