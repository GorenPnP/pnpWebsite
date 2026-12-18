from django.db import transaction
from django.db.models import Q
from django.contrib import messages
from django.forms.models import inlineformset_factory
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST
from django.urls import reverse

from cards.models import Transaction
from character.models.char import Charakter
from log.create_log import logAuswertung
from core.decorators import spielleitung_only, verified_account

from shop.views.list import shopmodel_upgrade_list

from .forms import AuswertungForm, LarpAuswertungForm, get_RelUpgradeInLineForm


def _get_auswertung_formsets(char, data=None):
    formsets = []
    for model in shopmodel_upgrade_list:
        RelUpgrade = getattr(model, f"relupgrade{model._meta.model_name}_set").rel.related_model

        # create missing RelUpgrade entries for char
        missing_items = model.objects.filter(Q(**{f"rel{model._meta.model_name}__char": char}) & ~Q(pk__in=RelUpgrade.objects.filter(char=char).values_list("item__pk", flat=True))).distinct()[:]
        if len(missing_items):
            RelUpgrade.objects.bulk_create([RelUpgrade(char=char, item=i) for i in missing_items])

        formsets.append({
            "model_name": model._meta.verbose_name_plural,
            "formset": inlineformset_factory(
                Charakter, RelUpgrade,
                form=get_RelUpgradeInLineForm(RelUpgrade), 
                extra=0, can_delete=False, can_delete_extra=False
            )(data=data, instance=char, prefix=model._meta.model_name)
        })
    return formsets


@require_POST
@verified_account
@spielleitung_only()
def post_auswertung(request, *args, **kwargs):
    object = get_object_or_404(Charakter.objects.prefetch_related("card"), pk=kwargs["pk"])
    if (object.eigentümer == None or object.in_erstellung == True):
                return redirect("character:show", args=[object.pk])

    form = LarpAuswertungForm(request.POST) if object.larp else AuswertungForm(request.POST)
    formsets = [f["formset"] for f in _get_auswertung_formsets(object, request.POST)]


    # clean
    form.full_clean()
    for f in formsets: f.clean()

    # all valid?
    if not form.is_valid() or False in [f.is_valid() for f in formsets]:
        messages.error(request, "Etwas hat nicht geklappt :(")
        return redirect(request.build_absolute_uri())

    fields = {**form.cleaned_data}
    story = fields.pop("story", "") or "Zwischenauswertung"

    with transaction.atomic():

        # apply geld
        geld = fields.pop("geld")
        if geld:
            object.card.money += geld
            object.card.save(update_fields=["money"])
            Transaction.objects.create(receiver=object.card, amount=geld, reason=f"Storybelohnung '{story}'")

        # apply all other/numeric fields
        for k, v in fields.items():
            old_value = getattr(object, k)
            setattr(object, k, old_value + v)

        object.save(update_fields=fields)


        # handle upgrades in formsets
        log_punkte = []
        log_unlocked_upgrades = []
        for formset in formsets:
            for form in formset:
                instance = form.instance._meta.model.objects.select_related("item").get(pk=form.instance.pk)

                # points
                instance.points += form.cleaned_data["points"]
                instance.save(update_fields=["points"])

                # (un)lock upgrades
                prev_upgrades = set(instance.unlocked_upgrades.all())
                new_upgrades = set(form.cleaned_data["unlocked_upgrades"])
                if prev_upgrades.difference(new_upgrades):
                    # deleted
                    log_unlocked_upgrades.append(f"{', '.join(f"'{u.name}'" for u in prev_upgrades.difference(new_upgrades))} von {instance.item.name} verboten")

                if new_upgrades.difference(prev_upgrades):
                     # created
                    log_unlocked_upgrades.append(f"{', '.join(f"'{u.name}'" for u in new_upgrades.difference(prev_upgrades))} von {instance.item.name} freigeschaltet")

                instance.unlocked_upgrades.set(form.cleaned_data["unlocked_upgrades"])

                # prepare logging
                if form.cleaned_data["points"]: log_punkte.append(f"{form.cleaned_data['points']} Punkt/e für {instance.item.name}")
        
        if len(log_punkte): fields["upgrade_punkte"] = ", ".join(log_punkte)
        if len(log_unlocked_upgrades): fields["unlocked_upgrades"] = ", ".join(log_unlocked_upgrades)


        logAuswertung(object.eigentümer, object, story, {**fields, "geld": geld})
        # check ep for new stufe
        object.init_stufenhub()

    return redirect(reverse("character:show", args=[object.pk]))
