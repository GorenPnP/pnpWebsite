from functools import reduce
from operator import add

from django.apps import apps
from django.contrib import admin
from django.db.models import F, Q, Case, Exists, OuterRef, Value, When
from django.db.models.functions import Coalesce

from character.models.char import Charakter
from core.utils import CountSubquery
from shop.views.list import shopmodel_upgrade_list

from .models import *


class EffectAdmin(admin.ModelAdmin):
    list_display = ["target_fieldname", "wert", "has_custom_implementation", "target", "source"]
    list_filter = ["has_custom_implementation", "target_fieldname", "target_attribut", "target_fertigkeit",
    ]
    search_fields = [
        "target_fieldname",
        "target_attribut__titel",
        "target_fertigkeit__titel",
        
        "source_vorteil__titel",
        "source_nachteil__titel",
        "source_talent__titel",
        "source_gfsAbility__name",
        "source_klasse__titel",
        "source_klasseAbility__name",
        "source_shopBegleiter__name",
        "source_shopMagischeAusrüstung__name",
        "source_shopRüstung__name",
        "source_shopEinbaute__name",
        "source_Upgrade__name",
    ]

    def wert(self, obj):
        return obj.wert

    def target(self, obj):
        targets = [getattr(obj, "target_attribut", None), getattr(obj, "target_fertigkeit", None)]
        return [t.__str__() for t in targets if t] or self.get_empty_value_display()

    def source(self, obj):
        return obj.source

    def get_readonly_fields(self, request, obj=None):
        if obj: # all source_ readonly if editing an existing object
            fields = [*self.readonly_fields, *[field.replace('_id', '') for field in obj.__dict__.keys() if 'source_' in field]]
            return fields
        return self.readonly_fields

    def save_model(self, request, obj, form, change):
        # add RelEffects on create of Effect
        if not change:
            super().save_model(request, obj, form, change)
            source_fieldname, source_obj = [(field.replace('_id', ''), getattr(obj, field.replace('_id', ''))) for field, val in obj.__dict__.items() if 'source_' in field and val][0]

            source_fieldnames = {
                "source_vorteil": "relvorteil__teil",
                "source_nachteil": "relnachteil__teil",
                "source_talent": "reltalent__talent",
                "source_gfsAbility": "relgfsability__ability",
                "source_klasseAbility": "relklasseability__ability",
                "source_klasse": "relklasse__klasse",
            }
            source_shop_fieldnames = {
                "source_shopBegleiter": "relbegleiter__item",
                "source_shopMagischeAusrüstung": "relmagische_ausrüstung__item",
                "source_shopRüstung": "relrüstung__item",
                "source_shopEinbaute": "releinbaute__item",
            }

            # all normal:
            if source_fieldname in source_fieldnames:
                chars = Charakter.objects.filter(Q(**{source_fieldnames[source_fieldname]: source_obj}))

                # create RelEffects for chars by calling them individually for signals to fire    
                for char in chars: RelEffect.objects.create(effect=obj, target_char=char, is_active=True)
                return

            # all relitems:
            if source_fieldname in source_shop_fieldnames:
                fieldset = source_shop_fieldnames[source_fieldname].replace("__item", "_set")
                RelModel = getattr(Charakter, fieldset).field.remote_field.related_model

                chars = Charakter.objects.filter(Q(**{source_shop_fieldnames[source_fieldname]: source_obj})).annotate(
                    is_active = Exists(RelModel.objects.filter(char=OuterRef('pk'), item=source_obj, location="a")),
                )

                # create RelEffects for chars by calling them individually for signals to fire    
                for char in chars: RelEffect.objects.create(effect=obj, target_char=char, is_active=char.is_active)
                return

            # Upgrades in relitems:
            if source_fieldname == "source_Upgrade":
                subqs = {}
                active_subqs = {}
                for Model in shopmodel_upgrade_list:
                    model_name = Model._meta.model_name
                    UpgradeSlot = apps.get_model("character", f"upgradeslot{model_name}")
                    subqs[f"upgrades_{model_name}"] = CountSubquery(UpgradeSlot.objects.filter(relitem__char=OuterRef('pk'), upgrade=source_obj))
                    active_subqs[f"active_upgrades_{model_name}"] = CountSubquery(UpgradeSlot.objects.filter(Q(relitem__char=OuterRef('pk')) & Q(upgrade=source_obj) & Q(relitem__location="a")))

                chars = Charakter.objects.annotate(
                    **subqs,
                    upgrade_num=reduce(add, [Coalesce(F(f), Value(0)) for f in subqs.keys()], Value(0)),
                    upgrade_exists=Case(When(upgrade_num__gt=0, then=True), default=False),
                    
                    **active_subqs,
                    active_upgrade_num=reduce(add, [Coalesce(F(f), Value(0)) for f in active_subqs.keys()], Value(0)),
                    active_upgrade_exists=Case(When(active_upgrade_num__gt=0, then=True), default=False),
                ).filter(upgrade_exists=True)

                for char in chars: RelEffect.objects.create(effect=obj, target_char=char, is_active=char.active_upgrade_exists)

            return


        # get old and new data
        old_instance = Effect.objects.filter(pk=obj.pk).first() if change else None
        new_data = {k: v for k, v in form.cleaned_data.items() if k in ["wertaenderung", "wertaenderung_str", "target_fieldname", "target_attribut", "target_fertigkeit", "has_custom_implementation"]}

        # changes occurred?
        changes = [field for field, val in new_data.items() if getattr(old_instance, field) != val]
        if not changes: return super().save_model(request, obj, form, change)

        rel_pks = [*RelEffect.objects.filter(effect__pk=obj.pk, is_active=True).values_list("pk", flat=True)]

        # apply changes and populate them to RelEffects. save each RelEffect separately to trigger their Signals to de/activate
        for rel in RelEffect.objects.filter(pk__in=rel_pks):
            rel.is_active = False
            rel.save(update_fields=["is_active"])

        super().save_model(request, obj, form, change)

        for rel in RelEffect.objects.filter(pk__in=rel_pks):
            rel.is_active = True
            rel.save(update_fields=["is_active"])



admin.site.register(Effect, EffectAdmin)
admin.site.register(RelEffect)