from functools import reduce

from django.apps import apps
from django.db.models import Q
from django.db.models.signals import pre_save, post_save, pre_delete, post_delete
from django.dispatch import receiver

from character.models.char import Charakter
from character.models.rel import RelAttribut, RelVorteil, RelNachteil, RelTalent, RelKlasse, RelKlasseAbility, RelGfsAbility
from character.models.relshop import RelBegleiter, UpgradeSlot, RelMagische_Ausrüstung, RelRüstung, RelEinbaute

from .models import *

upgrade_slot_decorators = lambda signal: [receiver(signal, sender=m) for m in apps.get_models("character") if not m._meta.abstract and issubclass(m, UpgradeSlot)]


@receiver(pre_save, sender=RelEffect)
def de_activate_effect_on_save(sender, instance, **kwargs):
    old_instance = sender.objects.filter(id=instance.id).first()
    
    if (not old_instance and instance.is_active) or\
       (old_instance and not old_instance.is_active and instance.is_active):
        instance.activate(False)

    if old_instance and old_instance.is_active and not instance.is_active:
        instance.deactivate(False)


@receiver(pre_delete, sender=RelEffect)
def deactivate_effect_on_delete(sender, instance, **kwargs):
    if instance.is_active:
        instance.deactivate(False)


@receiver(post_save, sender=RelVorteil)
@receiver(post_save, sender=RelNachteil)
@receiver(post_save, sender=RelTalent)
@receiver(post_save, sender=RelGfsAbility)
@receiver(post_save, sender=RelKlasse)
@receiver(post_save, sender=RelKlasseAbility)
@receiver(post_save, sender=RelBegleiter)
@receiver(post_save, sender=RelMagische_Ausrüstung)
@receiver(post_save, sender=RelRüstung)
@receiver(post_save, sender=RelEinbaute)
def apply_effect_on_rel_relation(sender, instance, created, **kwargs):
    if not created or\
        ("effect_signals" in getattr(instance, "char", instance.relitem.char).processing_notes and getattr(instance, "char", instance.relitem.char).processing_notes["effect_signals"] == "ignore"):
         return

    effect_qs: QuerySet[Effect] = []
    is_active = True  # to decide if RelEffect.is_active True / False
    target_char: Charakter = getattr(instance, "char", None)
    if sender in [RelVorteil, RelNachteil]:
        effect_qs = instance.teil.effect_set.all()
    elif sender == RelTalent:
        effect_qs = instance.talent.effect_set.all()
    elif sender in [RelGfsAbility, RelKlasseAbility]: 
        effect_qs = instance.ability.effect_set.all()
    elif sender == RelKlasse: 
        effect_qs = instance.klasse.effect_set.all()
    elif sender in [RelBegleiter, RelMagische_Ausrüstung, RelRüstung, RelEinbaute]:
        is_active = instance.location == "a"
        effect_qs = instance.item.effect_set.all()
    elif issubclass(sender, UpgradeSlot):
        is_active = instance.relitem.location == "a"
        target_char = instance.relitem.char
        effect_qs = Effect.objects.filter(source_Upgrade__in=instance.relitem.item.possible_upgrades.all())

    for effect in effect_qs:

        if not effect.has_custom_implementation:
            RelEffect.objects.create(
                effect=effect,
                target_char=target_char,
                is_active=is_active,
            )
        else:
            if (sender == RelVorteil and effect.source_vorteil.titel == "Inselbegabung") or\
               (sender == RelNachteil and effect.source_nachteil.titel.startswith("Defizit")):
                RelEffect.create(
                    effect=effect,
                    target_char=instance.char,
                    target_attribut=RelAttribut.objects.get(char=instance.char, attribut=instance.attribut) if getattr(instance, "attribut", None) else None,
                )

            # HP durch Haustier-Fels
            if sender == RelBegleiter and effect.source_shopBegleiter.name == "Haustier-Fels":
                RelEffect.create(
                    effect=effect,
                    target_char=instance.char,
                    wertaenderung=effect.wertaenderung,
                    wertaenderung_str=effect.wertaenderung_str,
                    is_active=instance.location == "a",
                )

                # apply_hp_effect_of_haustierfels(Charakter, instance.char)
                instance.char.save(update_fields=["HPplus_fix"])

# apply @receiver(post_save, sender=UpgradeSlot) for all subclasses of character.UpgradeSlot to apply_effect_on_rel_relation()
apply_effect_on_rel_relation = reduce(lambda f, dec: dec(f), upgrade_slot_decorators(post_save), apply_effect_on_rel_relation)


@receiver(post_delete, sender=RelVorteil)
@receiver(post_delete, sender=RelNachteil)
@receiver(post_delete, sender=RelTalent)
@receiver(post_delete, sender=RelGfsAbility)
@receiver(post_delete, sender=RelKlasse)
@receiver(post_delete, sender=RelKlasseAbility)
@receiver(post_delete, sender=RelBegleiter)
@receiver(post_delete, sender=RelMagische_Ausrüstung)
@receiver(post_delete, sender=RelRüstung)
@receiver(post_delete, sender=RelEinbaute)
def delete_releffects_when_deleting_source(sender, instance, **kwargs):
    source_filter = None
    if issubclass(sender, UpgradeSlot):
        source_filter = Q(effect__source_Upgrade=getattr(instance, "upgrade", None)) & Q(target_char=instance.relitem.char) & Q(is_active=(instance.relitem.location == "a"))
    else:
        # use getattr(), because filters will be built for EVERY option on ANY one call. And a RelVorteil has no .location
        source_filter = {
            RelVorteil: Q(effect__source_vorteil=getattr(instance, "teil", None)) & Q(target_char=getattr(instance, "char", None)),
            RelNachteil: Q(effect__source_nachteil=getattr(instance, "teil", None)) & Q(target_char=getattr(instance, "char", None)),
            RelTalent: Q(effect__source_talent=getattr(instance, "talent", None)) & Q(target_char=getattr(instance, "char", None)),
            RelGfsAbility: Q(effect__source_gfsAbility=getattr(instance, "ability", None)) & Q(target_char=getattr(instance, "char", None)),
            RelKlasse: Q(effect__source_klasse=getattr(instance, "klasse", None)) & Q(target_char=getattr(instance, "char", None)),
            RelKlasseAbility: Q(effect__source_klasseAbility=getattr(instance, "ability", None)) & Q(target_char=getattr(instance, "char", None)),
            RelBegleiter: Q(effect__source_shopBegleiter=getattr(instance, "item", None)) & Q(target_char=getattr(instance, "char", None)) & Q(is_active=(getattr(instance, "location", None)=="a")),
            RelMagische_Ausrüstung: Q(effect__source_shopMagischeAusrüstung=getattr(instance, "item", None)) & Q(target_char=getattr(instance, "char", None)) & Q(is_active=(getattr(instance, "location", None)=="a")),
            RelRüstung: Q(effect__source_shopRüstung=getattr(instance, "item", None)) & Q(target_char=getattr(instance, "char", None)) & Q(is_active=(getattr(instance, "location", None)=="a")),
            RelEinbaute: Q(effect__source_shopEinbaute=getattr(instance, "item", None)) & Q(target_char=getattr(instance, "char", None)) & Q(is_active=(getattr(instance, "location", None)=="a")),
        }[sender]

    # delete only one releffect per effect: On two, same Rüstung that are both (in)active, delete only one Effect on deleting 1 Rüstung. Leave the other for the other Rüstung.
    pks = RelEffect.objects.filter(source_filter).order_by("effect_id", "pk").distinct("effect_id").values_list("pk", flat=True)
    RelEffect.objects.filter(pk__in=pks).delete()

# apply @receiver(post_delete, sender=UpgradeSlot) for all subclasses of character.UpgradeSlot to delete_releffects_when_deleting_source()
apply_effect_on_rel_relation = reduce(lambda f, dec: dec(f), upgrade_slot_decorators(post_delete), delete_releffects_when_deleting_source)


########################## following: custom for Haustier-Fels #########################


@receiver(pre_save, sender=Charakter)
def apply_hp_effect_of_haustierfels(sender, instance, **kwargs):
    # not on create
    if instance.pk is None: return

    kHpPlus_fix_effects = instance.releffect_set.filter(is_active=True, effect__target_fieldname="character.Charakter.HPplus_fix")[:]
    first_effect = kHpPlus_fix_effects[0] if kHpPlus_fix_effects else None
    new_fix = None

    # Haustier-Fels is not / not the only one affecting the character's kHp plus fix
    if len(kHpPlus_fix_effects) != 1 or not getattr(first_effect.effect, "source_shopBegleiter", None) or first_effect.effect.source_shopBegleiter.name != "Haustier-Fels":
        new_fix = min([e.wert for e in kHpPlus_fix_effects]) if len(kHpPlus_fix_effects) else None

    # only Haustier-Fels
    else:
    
        # für jede Stufe des Charakters 1 HP K.
        fels_hp = instance.stufe

        # keep HPplus and add the benefit
        new_fix = instance.HPplus + fels_hp

        if fels_hp != first_effect.wert:
            fieldname = "wertaenderung_str" if first_effect.effect.target_fieldname.endswith("_str") else "wertaenderung"
            setattr(first_effect, fieldname, fels_hp)
            first_effect.save(update_fields=[fieldname])

    # update kHPplus_fix if changed
    if new_fix != instance.HPplus_fix:
        instance.HPplus_fix = new_fix
        instance.save(update_fields=["HPplus_fix"])

@receiver(post_delete, sender=RelEffect)
def deactivate_hp_effect_of_haustierfels_on_delete(sender, instance, **kwargs):
    if instance.effect.target_fieldname == "character.Charakter.HPplus_fix" and not instance.target_char.releffect_set.filter(effect__target_fieldname="character.Charakter.HPplus_fix").exists():

        # don't use char.save(update_fields=["HPplus_fix"]); char.save() here, because on char deletion the char/other char-relations are gone by now.
        # this query can execute even without an object selected by .filter()
        Charakter.objects.filter(pk=instance.target_char_id).update(HPplus_fix=None)