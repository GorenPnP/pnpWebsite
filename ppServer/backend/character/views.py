import locale, re, math
from functools import reduce  
from operator import add
from typing import Any, Dict

from django.apps import apps
from django.contrib import messages
from django.contrib.admin.models import ContentType, LogEntry, CHANGE
from django.core.exceptions import FieldDoesNotExist
from django.db import transaction
from django.db.models import Q, ManyToManyField, ManyToManyRel, ManyToOneRel, OneToOneRel, Value, F, CharField, OuterRef, Case, When, Count, Window
from django.db.models.functions import Concat, Coalesce
from django.db.utils import IntegrityError
from django.forms.models import BaseInlineFormSet, inlineformset_factory
from django.http import HttpResponseRedirect, JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import render, redirect, get_object_or_404
from django.template import TemplateDoesNotExist, loader as TemplateLoader
from django.urls import reverse
from django.utils.html import format_html
from django.views.decorators.http import require_GET, require_POST
from django.views.generic import DetailView
from django.views.generic.base import TemplateView
from django.views.generic.edit import CreateView

import django_tables2 as tables

from base.abstract_views import GenericTable
from campaign.forms import AuswertungForm, LarpAuswertungForm
from campaign.views import _get_auswertung_formsets
from cards.models import Card, Transaction
from effect.models import RelEffect
from log.create_log import render_number
from log.models import Log
from core.decorators import verified_account
from core.mixins import VerifiedAccountMixin, SpielleitungOnlyMixin, CopiesCharsMixin
from core.utils import ConcatSubquery, CountSubquery, SumSubquery
from shop.views.list import shopmodel_list, shopmodel_upgrade_list

from .enums import gruppen_enum
from .forms import *
from .models.char import Charakter, Tag as CharTag, CurrentStory
from .models.rel import *
from .models.relshop import RelRamsch, RelShop
from .permissions import *
from .utils import validate_RelModel

locale.setlocale(locale.LC_NUMERIC, "de_DE.utf8")

# get changes caused by upgrades
upgrade_modifications = {
    'schaden': {"type": "char", "mode": "append"},
    'schadensart': {"type": "char", "mode": "replace"},
    'dk': {"type": "int", "mode": "append"},
    'schuss': {"type": "int", "mode": "append"},
    'präzision': {"type": "int", "mode": "append"},
    'reichweite': {"type": "float", "mode": "append"},
    'wirkbereich': {"type": "char", "mode": "append"},
    'wirkdauer': {"type": "char", "mode": "append"},
    'händigkeit': {"type": "icon", "mode": "replace"},
    'feuerrate': {"type": "char", "mode": "replace"},  
    'hp': {"type": "char", "mode": "append"},
    'schutz': {"type": "char", "mode": "append"},
    'damage_speciality': {"type": "char", "mode": "append"},
    'haltbarkeit': {"type": "int", "mode": "append"},
    'physische_reaktion': {"type": "char", "mode": "append"},
    'astrale_reaktion': {"type": "char", "mode": "append"},
    'physischer_widerstand': {"type": "char", "mode": "append"},
    'astraler_widerstand': {"type": "char", "mode": "append"},
    'manaverbrauch': {"type": "int", "mode": "append"},
}
class CharacterListView(VerifiedAccountMixin, TemplateView):
    template_name = "character/index.html"

    def get_context_data(self, **kwargs: Any) -> Dict[str, Any]:

        char_qs = Charakter.objects.prefetch_related("eigentümer", "tags").filter(in_erstellung=False).order_by('name')
        if not self.request.user.has_perm(CustomPermission.SPIELLEITUNG.value):
            char_qs = char_qs.filter(eigentümer=self.request.spieler)

        return {
            'charaktere': char_qs,
            "num_all_chars": char_qs.count(),
            "tags": CharTag.objects.filter(spieler=self.request.spieler).annotate(num=Count("charakter")).order_by("name"),
            'topic': "Charaktere",
            "plus": "+ Charakter",
            "plus_url": reverse('create:gfs'),
        }

    def get(self, request, *args, **kwargs):
        tagname = self.request.GET["tag"] if "tag" in self.request.GET else None
        context = self.get_context_data(**kwargs)

        if tagname and CharTag.objects.filter(name=tagname, spieler=self.request.spieler).exists():
            context["charaktere"] = context["charaktere"].filter(tags__name=tagname)

        return self.render_to_response(context)

    def post(self, *args, **kwargs):
        create_tag_form = CreateTagForm({"name": self.request.POST.get("name"), "spieler": self.request.spieler})
        create_tag_form.full_clean()
        if create_tag_form.is_valid():
            create_tag_form.save()

            messages.success(self.request, "Neuer Tag angelegt")
        else:
            messages.error(self.request, format_html(f"Tag konnte nicht angelegt werden: {create_tag_form.errors}"))
        return redirect(reverse("character:index"))


class ShowView(VerifiedAccountMixin, DetailView):

    template_name = "character/show.html"
    model = Charakter
    queryset = Charakter.objects.prefetch_related(
        "gfs__eigenschaften", "persönlichkeit", "religion", "beruf", "relfertigkeit_set__fertigkeit__attribut", "relgruppe_set",
        "relklasse_set__klasse", "relklasseability_set__ability", "relattribut_set__attribut", "reltalent_set__talent",
        "relgfsability_set__ability", "affektivität_set",
        "relzauber_set__item", "relritual_rune_set__item", "relfernkampfwaffe_set__item", "relnahkampfwaffe_set__item",
        "relmunition_set__item", "relmagische_ausrüstung_set__item", "relrüstung_set__item",
        "reltechnik_set__item", "relfahrzeug_set__item", "releinbaute_set__item", "relalchemie_set__item",
        "reltinker_set__item", "relbegleiter_set__item", "relramsch_set", "card"
    )

    def get_item_qs(self, model: type[RelShop] or RelRamsch, char: Charakter) -> QuerySet[type[RelShop] or RelRamsch]:
        """ uses model to return the url to a template as string to use for rendering an item in a list """

        # get template
        model_name = model._meta.model_name[3:]
        template = 'character/relitem_list_item/default.html'
        try:
            TemplateLoader.get_template(f'character/relitem_list_item/{model_name}.html')
            template = f'character/relitem_list_item/{model_name}.html'
        except TemplateDoesNotExist:
            pass


        # get detail_url
        detail_url = reverse("character:relitem_upgrade_detail", args=[model, 0]).replace('0', '')
        use_sell_multiple_url = reverse('character:remove_items', args=[model])

        # form queryset
        qs = model.objects.select_related("char").filter(char=char)\
            .annotate(
                template = Value(template),     # needed to render this item nicely
                model_name = Value(model_name),
                model_verbose_name = Value(apps.get_model("shop", model_name)._meta.verbose_name if model != RelRamsch else "Ramsch"),
                detail_url = Concat(Value(detail_url), F("pk"), output_field=CharField()),
                use_sell_multiple_url = Value(use_sell_multiple_url, output_field=CharField()),
            )
        # add num and effects of applied upgrades to display
        if model_name in [m._meta.model_name for m in shopmodel_upgrade_list]:
            UpgradeSlot = model.upgradeslot_set.rel.related_model

            # subqueries for inflienced_fields of applied upgrades
            subqs = {
                field: ConcatSubquery(UpgradeSlot.objects.filter(upgrade__influenced_field=field, relitem=OuterRef("pk")).values("upgrade__field_value"), separator=" + ")
                for field in upgrade_modifications
            }
            subqs["manaverbrauch"] = SumSubquery(UpgradeSlot.objects.filter(relitem=OuterRef("pk")), "upgrade__manaverbrauch")

            # annoate with effects and #slots, # used slots
            qs = qs.annotate(
                **subqs,
                num_slots = Coalesce(SumSubquery(apps.get_model("shop", f"slot{model_name}").objects.filter(Q(item=OuterRef("item__pk"))), "num"), 0),
                num_used_slots = Coalesce(CountSubquery(UpgradeSlot.objects.filter(relitem=OuterRef("pk"))), 0),
            )
        if model != RelRamsch: qs = qs.select_related("item")
        else: qs = qs.annotate(is_ramsch = Value(True))
        if model == RelFernkampfwaffe: qs = qs.prefetch_related("item__munition")
        return qs.order_by("item", "-notizen")

    def get(self, request, *args, **kwargs):
        if not self.request.user.has_perm(CustomPermission.SPIELLEITUNG.value) and not Charakter.objects.filter(pk=kwargs["pk"], eigentümer=self.request.spieler).exists():
            return redirect("character:index")

        return super().get(request, *args, **kwargs)


    def get_context_data(self, **kwargs: Any) -> Dict[str, Any]:
        context = super().get_context_data(**kwargs)

        char = context["object"]
        self._rel_attribute = {rel.attribut.titel: rel for rel in char.relattribut_set.all()}
        self._gruppen_fg = {rel.gruppe: rel.fg for rel in char.relgruppe_set.all()}
        curr_story, _ = CurrentStory.objects.get_or_create(char=char)

        return {
            **context,
            "topic":  char.name,
            "app_index": "Charaktere",
            "app_index_url": reverse("character:index"),
            "plus": "Historie",
            "plus_url": reverse("character:history", args=[char.id]),
            "story_notes_form": StoryNotesForm(instance=curr_story),
            "spend_money_form": SpendMoneyForm(sender_card=char.card),
            "regex_escaped_name": re.escape(char.name),

            **self.get_personal(char),
            **self.get_resources(char),
            **self.get_calculated(char),
            **self.get_attr(char),
            **self.get_fert(char),
            **self.get_hp(char),
            **self.get_spF_wF(char),
            **self.get_teils(char),
            **self.get_talent(char),
            **self.get_gfs_ability(char),
            **self.get_klasse_ability(char),
            **self.get_affektivität(char),
            **self.get_inventory(char),
            **self.get_effekte(char),
            **self.get_auswertung(char),
        }


    def get_personal(self, char):
        gfs = f"<a class='text-white' href='{reverse('wiki:stufenplan', args=[char.gfs.id])}'>{char.gfs.titel}</a>" if char.gfs is not None else '-'
        gfs_eigenschaften = ''.join([f"<li><b>{e.name}:</b> {e.beschreibung}</li>" for e in char.gfs.eigenschaften.all()])
        gfs_eigenschaften = format_html(f"<ul class='m-0'>{gfs_eigenschaften}</ul>") if gfs_eigenschaften else "-"

        further_notes = ""
        if char.no_MA_MG: further_notes = Charakter.no_MA_MG.field.verbose_name + "\n\n"
        elif char.no_MA: further_notes = Charakter.no_MA.field.verbose_name + "\n\n"

        fields = [
                ["Name", char.name],
                ["Gfs (Stufe)", format_html(f"{gfs} ({char.skilltree_stufe})")],
                ["Gfs-Eigenschaften", gfs_eigenschaften],
                ["Persönlichkeit", char.persönlichkeit.titel if char.persönlichkeit else "-"],
                ["Geschlecht", char.geschlecht],
                ["Alter", f"{char.alter} Jahr{'e' if char.alter != 1 else ''}"],
                ["Größe", f"{char.größe} cm"],
                ["Gewicht", f"{char.gewicht} kg"],
                ["Religion", char.religion.titel if char.religion else ""],
                ["Augenfarbe", char.augenfarbe],
                ["Hautfarbe", char.hautfarbe],
                ["Haarfarbe", char.haarfarbe],
                ["Sexualität", char.sexualität],
                ["präferierter Arm", char.präf_arm],
                ["Beruf", char.beruf.titel if char.beruf else ""],
                ["Notizen", format_html(re.sub("\n", "<br>", further_notes + char.notizen, 0, re.MULTILINE))],
                ["persönliche Ziele", format_html(re.sub("\n", "<br>", char.persönlicheZiele, 0, re.MULTILINE))],
        ]
        if not char.larp:
            fields.insert(3, ["Klassen (Stufe)", ", ".join([f"{rel.klasse.titel} ({rel.stufe})" for rel in char.relklasse_set.all()]) or "-"])

        return {
            "personal__fields": [[k, v if v else "-"] for k, v in fields]
        }

    def get_resources(self, char):
        fields = [
            ["Geld", format_html(f"{render_number(char.geld)} Drachmen (<a class='text-white' href='{reverse('cards:show', args=[char.card.pk])}'>alle Transaktionen -></a>)")],
            ["SP", char.sp],
            ["IP", char.ip],
            ["TP", char.tp],
            ### add here ###
            ["Prestige", render_number(char.prestige)],
            ["Verzehr", render_number(char.verzehr)],
            ["Manifest", char.manifest - char.sonstiger_manifestverlust if char.manifest_fix is None else char.manifest_fix],
            ["Konzentration", char.konzentration if char.konzentration_fix is None else char.konzentration_fix],
            ["Krit-Angriff", char.crit_attack],
            ["Krit-Verteidigung", char.crit_defense],
        ]

        stufe = char.stufe
        if char.larp:
            fields.insert(4, ["LARP-Ränge (entspricht Stufe)", f"{render_number(char.larp_rang)} ({stufe})"])
        else:
            fields.insert(4, ["EP (Stufe)", f"{render_number(char.ep)} ({stufe})"])

        # collect unused Upgrade points (format {item_type, item_name, points}[] of all RelUpgrades with points > 0)
        upgrade_points = sorted([
            entry for m in apps.get_models("character") if issubclass(m, RelUpgrade) for entry in m.objects.filter(char=char, points__gt=0).annotate(
                # verbose_name of item's model
                item_type=Value(m.item.field.related_fields[0][0].related_model._meta.verbose_name)
            ).values("item_type", "item__name", "points")
        ], key=lambda entry: f"{entry['item_type']}|||{entry['item__name']}")
        if char.zauber_upgrade_points or len(upgrade_points):
            li_items = [f'<li>{i["item_type"]} <b>{i["item__name"]}</b>: {i["points"]} Punkt{'e' if i["points"] > 1 else ''}</li>' for i in upgrade_points]
            if char.zauber_upgrade_points:
                li_items.append(f"<li><b>beliebiger Zauber</b>: {char.zauber_upgrade_points} Punkt{'e' if char.zauber_upgrade_points > 1 else ''}</li>")

            fields.append(["Upgrade-Punkte", format_html('<ul>' + ''.join(li_items) + "</ul>")])

        # collect unused Upgrades (format {item_type, item_name, num, upgrade}[] of all OwnUpgrades)
        upgrades = sorted([
            entry for m in apps.get_models("character") if issubclass(m, OwnUpgrade) for entry in m.objects.filter(relUpgrade__char=char).annotate(
                # verbose_name of relUpgrade.item's model
                item_type=Value(m.relUpgrade.field.related_model.item.field.related_fields[0][0].related_model._meta.verbose_name)
            ).values("item_type", "relUpgrade__item__name", "num", "upgrade__name")
        ], key=lambda entry: f"{entry['item_type']}|||{entry['relUpgrade__item__name']}")
        if len(upgrades):
            fields.append(["unverteilte Upgrades", format_html('<ul>' + ''.join([f'<li>{i["item_type"]} <b>{i["relUpgrade__item__name"]}</b>: {i["num"]}x {i["upgrade__name"]}</li>' for i in upgrades]) + "</ul>")])

        return {
            "resources__fields": [[k, v if v else 0] for k, v in fields]
        }

    def get_calculated(self, char):
        MA_relattr = self._rel_attribute["MA"]
        MA_raw = MA_relattr.aktuellerWert if MA_relattr.aktuellerWert_fix is None else MA_relattr.aktuellerWert_fix
        attrs = { attr_name: rel.aktuell() for attr_name, rel in self._rel_attribute.items() }

        num = lambda n: "{0:.1f}".format(n) if type(n) is float else n
        return {
            "calculated__fields": [
                ["Initiative", num(char.initiative)],
                ["Manaoverflow", num((attrs["WK"] + MA_raw)*3 + char.manaoverflow_bonus)],

                ["physische Reaktion", num(char.physische_reaktion)],
                ["physischer Widerstand", f"{' + '.join([f'{v}' for v in char.physischer_widerstand if v])} HP"],
                ["astrale Reaktion", ' + '.join([f'{v}' for v in char.astrale_reaktion if v])],
                ["astraler Widerstand", f"{' + '.join([f'{v}' for v in char.astraler_widerstand if v])} HP"],
                ["Bewegung Laufen", f'{num(char.gfs.base_movement_speed + attrs["SCH"] + char.speed_laufen_bonus)}m'],
                ["Bewegung Schwimmen", f'{num((char.gfs.base_movement_speed + attrs["SCH"])/2 + char.speed_schwimmen_bonus)}m'],
                ["Bewegung Fliegen", f'{num((char.gfs.base_movement_speed + attrs["SCH"])*2 + char.speed_fliegen_bonus)}m'],
                ["Bewegung Astral", f'{num((char.gfs.base_movement_speed + attrs["SCH"])*4 + char.speed_astral_bonus)}m'],
                ["Tragfähigkeit", f'{num(attrs["ST"]*3 + attrs["GES"])}kg'],
                ["Heben", f'{num(attrs["ST"]*4 + attrs["N"])}kg / Erfolg'],
                ["Ersticken", f'nach {num(attrs["ST"]*3 + attrs["VER"]*3)} sek'],
                ["Immunsystem (W100)", num(attrs["ST"]*4 + attrs["VER"]*3 + attrs["WK"]*2 + char.immunsystem_bonus)],
                ["Glück", char.glück],
                ["Sanität", char.sanität],
                ["Regeneration", f'{num(attrs["ST"] + attrs["WK"] + char.nat_regeneration_bonus)}HP / Tag'],
            ]
        }

    def get_attr(self, char):

        class AttrTable(tables.Table):
            class Meta:
                model = RelAttribut
                fields = ("attribut__titel", "aktuellerWert", "maxWert")
                orderable = False
                attrs = {"class": "table table-dark table-striped table-hover"}

            def render_attribut__titel(self, value, record):
                if value == "MA" and not record.char.no_MA_MG and record.char.no_MA:
                    return "Managetik (MG)"
                return f"{record.attribut.beschreibung} ({value})"

            def render_aktuellerWert(self, value, record):
                if record.aktuellerWert_fix is not None:
                    return record.aktuellerWert_fix
                return str(value) + (f"+{record.aktuellerWert_bonus}" if record.aktuellerWert_bonus else "")

            def render_maxWert(self, value, record):
                return value if record.maxWert_fix is None else record.maxWert_fix

        return {
            "attr__table": AttrTable(char.relattribut_set.all()),
        }

    def get_fert(self, char):
        class FertTable(tables.Table):
            class Meta:
                model = RelFertigkeit
                fields = ("fertigkeit__titel", "fertigkeit__attribut__titel", "fp", "fg", "fp_bonus", "pool","fertigkeit__gruppe")
                orderable = False
                attrs = {"class": "table table-dark table-striped table-hover"}
                row_attrs = {
                    "class": lambda record:
                        ("impro_possible" if record["impro_possible"] else " ") +
                        ("fert_impossible" if not record["impro_possible"] and record["fp"] == 0 else " ")
                }

            def render_fertigkeit__attribut__titel(self, value):
                if value == "MA" and char.no_MA and not char.no_MA_MG:
                    return "MG"
                return value

            def render_fg(self, value):
                return format_html(f"<i>{value}</i>")

            def render_fp_bonus(self, value):
                return f"+{value}" if value else "-"

            def render_pool(self, value, record):
                return format_html(f"<b>{value}</b>") if record["impro_possible"] or record["fp"] else "-"

            def render_fertigkeit__gruppe(self, value):
                return [name for token, name in gruppen_enum if token == value][0]

        qs_fert = char.relfertigkeit_set.all().prefetch_related("fertigkeit__attribut").annotate(
            fg=Value(1),
            pool=Value(1),
            impro_possible=F("fertigkeit__impro_possible"),
        ).values("fertigkeit__titel", "fertigkeit__attribut__titel", "fp", "fg", "fp_bonus", "pool", "fertigkeit__gruppe", "impro_possible")

        for fert in qs_fert:
            fert["fg"] = self._gruppen_fg[fert["fertigkeit__gruppe"]]

            relattr = self._rel_attribute[fert["fertigkeit__attribut__titel"]]
            fert["pool"] = sum([relattr.aktuell(), fert["fp"], fert["fp_bonus"], fert["fg"]])

        return {
            "fert__table": FertTable(qs_fert),
        }

    def get_hp(self, char):
        khp = char.kHP
        ghp = char.gHP

        return {
            "hp__k_fields": [
                ["HP durch Stärke", khp["attribut"]],
                ["HP durch Stufe", khp["stufe"]],
                ["HP-Bonus", khp["bonus"]],
                [format_html("<b>Körperliche HP</b>"), format_html(f"<b>{khp['total']}</b>")],
            ],
            "hp__g_fields": [
                ["HP durch Willenskraft", ghp["attribut"]],
                ["HP durch Stufe", ghp["stufe"]],
                ["HP-Bonus", ghp["bonus"]],
                [format_html("<b>geistige HP</b>"), format_html(f"<b>{ghp['total']}</b>")],
            ],
        }

    def get_spF_wF(self, char):
        attr = {attr_titel: rel.aktuell() for attr_titel, rel in self._rel_attribute.items()}
        fert = {rel.fertigkeit.titel: attr[rel.fertigkeit.attribut.titel] + self._gruppen_fg[rel.fertigkeit.gruppe] + rel.fp + rel.fp_bonus for rel in char.relfertigkeit_set.all()}

        class SpezialTable(tables.Table):
            class Meta:
                model = RelSpezialfertigkeit
                fields = (
                    "spezialfertigkeit__titel", "attribute", "gesamt",
                    "fertigkeiten", "korrektur", "wp", "w20_probe"
                )
                orderable = False
                attrs = {"class": "table table-dark table-striped table-hover"}

            def render_gesamt(self, value, record):
                return sum([attr[attr_name] for attr_name in record.attribute.split(" + ")]) -5

            def render_korrektur(self, value, record):
                return math.floor(sum([fert[fert_name] for fert_name in record.fertigkeiten_names.split(";")]) / 2 + 0.5)

            def render_w20_probe(self, value, record):
                return sum([attr[attr_name] for attr_name in record.attribute.split(" + ")]) -5 + record.wp


        class WissenTable(tables.Table):
            class Meta:
                model = RelWissensfertigkeit
                fields = (
                    "wissensfertigkeit__titel", "attribute", "gesamt",
                    "fertigkeiten", "wp", "schwellwert"
                )
                orderable = False
                attrs = {"class": "table table-dark table-striped table-hover"}

            def render_gesamt(self, value, record):
                return sum([attr[attr_name] for attr_name in record.attribute.split(" + ")])

            def render_schwellwert(self, value, record):
                return sum([
                    *[attr[attr_name] for attr_name in record.attribute.split(" + ")],
                    *[fert[fert_titel] for fert_titel in record.fertigkeiten_names.split(";")],
                    record.wp * Wissensfertigkeit.WISSENSF_STUFENFAKTOR
                ])


        spezi_qs = char.relspezialfertigkeit_set.prefetch_related("spezialfertigkeit").all().annotate(
            attribute=Concat("spezialfertigkeit__attr1__titel", Value(" + "), "spezialfertigkeit__attr2__titel", output_field=CharField()),
            fertigkeiten_names=ConcatSubquery(Fertigkeit.objects.filter(spezialfertigkeit=OuterRef("spezialfertigkeit")).values("titel"), separator=";"),
            fertigkeiten=ConcatSubquery(Fertigkeit.objects.filter(spezialfertigkeit=OuterRef("spezialfertigkeit")).annotate(text=Concat("titel", Value(" ("), "attribut__titel", Value(")"), output_field=CharField())).values("text"), separator=", "),
            gesamt=Value(1),
            korrektur=Value(1),
            w20_probe=Value(1),
            wp=F("stufe")
        )

        wissen_qs = char.relwissensfertigkeit_set.prefetch_related("wissensfertigkeit").all().annotate(
            attribute=Concat("wissensfertigkeit__attr1__titel", Value(" + "), "wissensfertigkeit__attr2__titel", Value(" + "), "wissensfertigkeit__attr3__titel", output_field=CharField()),
            fertigkeiten_names=ConcatSubquery(Fertigkeit.objects.filter(wissensfertigkeit=OuterRef("wissensfertigkeit")).values("titel"), separator=";"),
            fertigkeiten=ConcatSubquery(Fertigkeit.objects.filter(wissensfertigkeit=OuterRef("wissensfertigkeit")).annotate(text=Concat("titel", Value(" ("), "attribut__titel", Value(")"), output_field=CharField())).values("text"), separator=", "),
            gesamt=Value(1),
            wp=F("stufe"),
            schwellwert=Value(1),
        )

        return {
            "spF_wF_spezial": SpezialTable(spezi_qs),
            "spF_wF_wissen": WissenTable(wissen_qs),
        }

    def get_teils(self, char):
        class TeilTable(tables.Table):
            class Meta:
                model = RelTeil
                fields = ("teil__titel", "teil__beschreibung", "notiz")
                orderable = False
                attrs = {"class": "table table-dark table-striped table-hover"}

            def render_notiz(self, value, record):
                return record.full_addons() or "—"

        return {
            "vorteil__table": TeilTable(char.relvorteil_set.prefetch_related("teil", "attribut", "fertigkeit", "engelsroboter").all().annotate(notiz=Value(" "))),
            "nachteil__table": TeilTable(char.relnachteil_set.prefetch_related("teil", "attribut", "fertigkeit", "engelsroboter").all().annotate(notiz=Value(" "))),
        }

    def get_talent(self, char):
        class TalentTable(tables.Table):
            class Meta:
                model = RelTalent
                fields = ("talent__titel", "talent__beschreibung")
                orderable = False
                attrs = {"class": "table table-dark table-striped table-hover"}

        return {
            "talent__table": TalentTable(char.reltalent_set.all())
        }

    def get_gfs_ability(self, char):
        class GfsAbilityTable(tables.Table):
            class Meta:
                model = RelGfsAbility
                fields = ("ability__name", "ability__beschreibung", "notizen")
                orderable = False
                attrs = {"class": "table table-dark table-striped table-hover"}

            def render_ability__name(self, value, record):
                stufenplan_entry = record.ability.gfsstufenplan

                return format_html(f"{value}<br><small><i>({stufenplan_entry.gfs.titel} {stufenplan_entry.basis.stufe})</i></small>")

        qs = char.relgfsability_set.prefetch_related("ability__gfsstufenplan__basis", "ability__gfsstufenplan__gfs").annotate(
            has_effect = Exists(RelEffect.objects.filter(effect__source_gfsAbility=OuterRef("ability__pk"), target_char=char, is_active=True))
        )
        return {
            "gfs_ability__table": GfsAbilityTable(qs.filter(has_effect=False)),
            "gfs_ability_effect__table": GfsAbilityTable(qs.filter(has_effect=True)),
        }

    def get_klasse_ability(self, char):
        class KlasseAbilityTable(tables.Table):
            class Meta:
                model = RelKlasseAbility
                fields = ("ability__name", "ability__beschreibung", "notizen")
                orderable = False
                attrs = {"class": "table table-dark table-striped table-hover"}

            def render_ability__name(self, value, record):
                stufenplan_entry = record.ability.klassestufenplan_set.first()
                base_entry = record.ability.klasse_set.first() if not stufenplan_entry else None

                klasse = stufenplan_entry.klasse.titel if stufenplan_entry else base_entry.titel
                stufe = stufenplan_entry.stufe if stufenplan_entry else "Basis"

                return format_html(f"{value}<br><small><i>({klasse} {stufe})</i></small>")

        qs = char.relklasseability_set.prefetch_related("ability__klasse_set", "ability__klassestufenplan_set__klasse").annotate(
            has_effect = Exists(RelEffect.objects.filter(effect__source_klasseAbility=OuterRef("ability__pk"), target_char=char, is_active=True))
        )
        return {
            "klasse_ability__table": KlasseAbilityTable(qs.filter(has_effect=False)),
            "klasse_ability_effect__table": KlasseAbilityTable(qs.filter(has_effect=True)),
        }

    def get_affektivität(self, char):
        class AffektivitätTable(tables.Table):
            class Meta:
                model = Affektivität
                fields = ("name", "wert", "notizen")
                orderable = False
                attrs = {"class": "table table-dark table-striped table-hover"}

        return {
            "affektivität__table": AffektivitätTable(char.affektivität_set.all())
        }

    def get_inventory(self, char):
        RelModels = [*[apps.get_model("character", f"Rel{Model._meta.model_name}") for Model in [m for m in shopmodel_list if m not in [Nahkampfwaffe, Fernkampfwaffe, Zauber, Ritual_Rune]]], RelRamsch]
        objects = [item for m in RelModels for item in self.get_item_qs(m, char)]

        return {
            "inventory": sorted(objects, key=lambda o: o.item.name.lower() if hasattr(o.item, "name") else o.item.lower()),
            "ramsch_form": CreateRamschForm(initial={"char": char.pk}),

            "zauber": self.get_item_qs(RelZauber, char),
            "ritual": self.get_item_qs(RelRitual_Rune, char),
            "nahkampf": self.get_item_qs(RelNahkampfwaffe, char),
            "fernkampf": self.get_item_qs(RelFernkampfwaffe, char),
            "munition": self.get_item_qs(RelMunition, char),
        }

    def get_effekte(self, char):
        class RelEffectTable(tables.Table):
            class Meta:
                model = RelEffect
                fields = ("wert", "fieldname", "source")
                orderable = False
                attrs = {"class": "table table-dark table-striped table-hover"}

            def render_wert(self, value, record):
                val = record.wert
                if record.is_active:
                    return val
                return format_html(f"<span class='text-muted text-decoration-line-through'>{val}</span>")

            def render_fieldname(self, value, record):
                display = record.effect.get_target_fieldname_display()
                if record.effect.has_custom_implementation and record.effect.target_fieldname == "character.Charakter.HPplus_fix" and record.effect.source.startswith("Haustier-Fels"): display = "Charakter: kHP plus"
                elif "RelAttribut" in record.effect.target_fieldname: display = f"{display} {record.target_attribut.attribut.titel if record.target_attribut else record.effect.target_attribut.titel}"
                elif "RelFertigkeit" in record.effect.target_fieldname: display = f"{display} {record.effect.target_fertigkeit.titel}"
    
                if record.is_active:
                    return display
                return format_html(f"<span class='text-muted text-decoration-line-through'>{display}</span>")

            def render_source(self, value, record):
                val = record.effect.source
                if record.is_active:
                    return val
                return format_html(f"<span class='text-muted text-decoration-line-through'>{val}</span>")

        return {
            "effect__table": RelEffectTable(
                char.releffect_set.prefetch_related(
                        "effect__target_attribut", "target_attribut__attribut",
                        "effect__target_fertigkeit",

                        "effect__source_vorteil",
                        "effect__source_nachteil",
                        "effect__source_talent",
                        "effect__source_gfsAbility",
                        "effect__source_klasse",
                        "effect__source_klasseAbility",
                        "effect__source_shopBegleiter",
                        "effect__source_shopMagischeAusrüstung",
                        "effect__source_shopRüstung",
                        "effect__source_shopEinbaute",
                    )\
                    .annotate(
                        fieldname=Value(" "),
                        source=Value(" "),
                    ).all()
                )
        }

    def get_auswertung(self, char):

        return {
            "auswertung_form": LarpAuswertungForm() if char.larp else AuswertungForm(),
            "auswertung_formsets": _get_auswertung_formsets(char),
        }


class HistoryView(VerifiedAccountMixin, tables.SingleTableMixin, TemplateView):

    class Table(GenericTable):
        class Meta:
            model = Log
            fields = ["spieler", "art", "notizen", "kosten", "timestamp"]
            attrs = GenericTable.Meta.attrs

    template_name = "character/history.html"
    model = Log
    table_class=Table

    def get_table_data(self):
        char = get_object_or_404(Charakter, pk=self.kwargs["pk"])
        return Log.objects.prefetch_related("spieler").filter(char=char, art__in=("s", "u", "i", "j", "l", "q", "w", "U", "S"))


    def get_context_data(self, **kwargs: Any) -> Dict[str, Any]:
        char = get_object_or_404(Charakter.objects.prefetch_related("card"), pk=self.kwargs["pk"])

        return super().get_context_data(
            **kwargs,
            topic = "Historie",
            app_index=char.name,
            app_index_url=reverse("character:show", args=[char.id]),

            priotable=char.processing_notes["priotable"] if "priotable" in char.processing_notes else None,

            card=char.card,
            transactions = char.card.get_transactions().annotate(
                card_uuid=Case(When(sender=char.card, then=F("receiver")), default=F("sender")),

                card_name=Subquery(Card.objects.filter(pk=OuterRef("card_uuid")).values("name")[:1]),
                card=Case(When(card_name=None, then=Subquery(Card.objects.filter(pk=OuterRef("card_uuid")).values("char__name")[:1])), default=F("card_name")),

                diff=Case(When(sender=char.card, then=Value(-1) * F("amount")), default=F("amount"), output_field=models.IntegerField()),
            )
        )


@require_GET
@verified_account
def delete_char(request, pk):
    # assert user requesting delete a character
    qs = Charakter.objects.filter(pk=pk)
    if not request.user.has_perm(CustomPermission.SPIELLEITUNG.value): qs = qs.filter(eigentümer=request.spieler)
    char = qs.first()

    # cannot find char
    if not char:
        messages.error(request, "Es ist nicht dein Charakter, den du löschen willst oder er existiert gar nicht.")
    # delete char
    else:
        try:
            char.delete()
            messages.success(request, f"{char.name} wurde gelöscht.")
        except IntegrityError as err:
            caught_constraint = err.__str__().split('\n')[0].split('violates check constraint')[-1]
            messages.error(request, f"{char.name} wurde nicht gelöscht. Es gab Probleme mit {caught_constraint}. Das passiert häufig, wenn zurzeit aktive Effekte nicht deaktiviert werden können (z.B. Attribut plötzlich negativ o.Ä.).")

    return redirect("character:index")

@require_POST
@verified_account
def edit_tag(request, pk):

    # assert user requesting to edit the chars of a tag
    tag = CharTag.objects.filter(pk=pk, spieler=request.spieler).first()
    if not tag:
        messages.error(request, "Das ist nicht dein Tag.")
        return redirect("character:index")

    # get all selected chars for the tag
    char_ids = [int(k.replace(f"tag-{tag.id}-char-", "")) for k, v in request.POST.items() if v == "on" and re.match(fr"^tag\-{tag.id}\-char\-\d+$", k)]
    chars = Charakter.objects.filter(id__in=char_ids)
    if not request.user.has_perm(CustomPermission.SPIELLEITUNG.value): chars = chars.filter(eigentümer=request.spieler)

    # set chars to db
    tag.charakter_set.set(chars)

    messages.success(request, f'Du hast Charaktere von Tag "{tag.name}" verändert.')
    return redirect("character:index")


@verified_account
def delete_tag(request, pk):

    # assert user requesting to edit the chars of a tag
    tag = CharTag.objects.filter(pk=pk, spieler=request.spieler).first()
    num_tags_and_chars_deleted = CharTag.objects.filter(pk=pk, spieler=request.spieler).delete()[0]
    if num_tags_and_chars_deleted == 0:
        messages.error(request, "Der Tag existiert nicht.")
        return redirect("character:index")

    messages.success(request, f'Du hast Tag "{tag.name}" gelöscht.')
    return redirect("character:index")


@verified_account
@require_POST
def add_ramsch(request, pk):
    # assert user requesting to add an item
    if not request.user.has_perm(CustomPermission.SPIELLEITUNG.value) and not Charakter.objects.filter(pk=pk, eigentümer=request.spieler).exists():
        messages.error(request, "Es ist nicht dein Charakter, dem du Items geben willst.")
        return redirect(reverse("character:show", args=[pk]))

    # validate incoming data
    try:
        form = CreateRamschForm(request.POST, request.FILES)
        form.full_clean()
        if not form.is_valid(): raise ValueError("form is not valid")
        if form.cleaned_data["char"].pk != pk: raise ValueError("pk on form is different")
    except:
        messages.error(request, "Anfrage fehlerhaft")
        return redirect(reverse("character:show", args=[pk]))

    # create entry
    fields = ["char", "icon", "item", "notizen"]
    RelRamsch.objects.bulk_create(
        [RelRamsch(**{field: form.cleaned_data[field] for field in fields}) for _ in range(form.cleaned_data["amount"])]
    )

    # log creation
    Log.objects.create(
        spieler=request.spieler,
        char=form.cleaned_data["char"],
        art="q", # Inventar-Item angelegt
        kosten="",
        notizen=f"{form.cleaned_data["amount"]}x {form.cleaned_data["item"]}",
    )

    messages.success(request, f"{form.cleaned_data["amount"]}x {form.cleaned_data["item"]} angelegt")
    return redirect(reverse("character:show", args=[pk]))


@verified_account
@require_POST
def spend_money(request, pk):
    char = get_object_or_404(Charakter.objects.prefetch_related("eigentümer", "card__char__eigentümer", "card__spieler"), pk=pk)

    # assert user requesting to add an item
    if not request.user.has_perm(CustomPermission.SPIELLEITUNG.value) and char.eigentümer != request.spieler:
        messages.error(request, "Es ist nicht dein Charakter, dessen Geld du ausgeben willst.")
        return redirect(reverse("character:show", args=[pk]))

    # validate incoming data
    try:
        form = SpendMoneyForm(request.POST, sender_card=char.card)
        form.full_clean()

        if not form.is_valid(): raise ValueError("form is not valid")
        if form.cleaned_data["sender"].char.pk != pk: raise ValueError("pk on form is different")
    except:
        messages.error(request, format_html(f"Geld ausgeben hat nicht geklappt {form.errors if form else ''}"))
        return redirect(reverse("character:show", args=[pk]))

    # spend money
    card = form.cleaned_data["sender"]
    card.money -= form.cleaned_data["amount"]
    card.save(update_fields=["money"])

    # receiver gets money
    if form.cleaned_data["receiver"] is not None:
        form.cleaned_data["receiver"].money += form.cleaned_data["amount"]
        form.cleaned_data["receiver"].save(update_fields=["money"])

    # create Transaction
    form.save()

    # add ramsch
    if form.cleaned_data["add_to_inventory"]:
        RelRamsch.objects.create(char=char, item=form.cleaned_data["reason"])

    # log
    Log.objects.create(
        spieler=request.spieler,
        char=char,
        art="e", # Geld ausgegeben
        kosten=f"{form.cleaned_data['amount']} Dr.",
        notizen=form.cleaned_data["reason"] + (f' an {form.cleaned_data["receiver"]}' if form.cleaned_data["receiver"] else ''),
    )
    if form.cleaned_data["receiver"] and form.cleaned_data["receiver"].char:
        Log.objects.create(
            spieler=request.spieler,
            char=form.cleaned_data["receiver"].char,
            art="g", # Geld bekommen
            kosten=f"{form.cleaned_data['amount']} Dr.",
            notizen=f'{form.cleaned_data["reason"]} von {card}',
        )

    messages.success(request, f"{form.cleaned_data['amount']:n} Dr. für {form.cleaned_data['reason']} ausgegeben")
    return redirect(reverse("character:show", args=[pk]))


@verified_account
@require_POST
def remove_sp(request, pk):
    # assert user requesting to add an item
    char = get_object_or_404(Charakter, pk=pk)
    if not request.user.has_perm(CustomPermission.SPIELLEITUNG.value) and char.eigentümer != request.spieler:
        messages.error(request, "Es ist nicht dein Charakter, dessen SP du ausgeben willst.")
        return redirect(reverse("character:show", args=[pk]))

    # has SP?
    if char.sp_fix is not None or char.sp < 1:
        messages.error(request, "Keine SP vorhanden")
        return redirect(reverse("character:show", args=[pk]))

    # spend SP
    char.sp -= 1
    char.save(update_fields=["sp"])

    # log
    Log.objects.create(
        spieler=request.spieler,
        char=char,
        art="k", # SP ausgegeben
        kosten=f"1 SP",
        notizen="in einer Story",
    )

    messages.success(request, f"1 SP ausgegeben")
    return redirect(reverse("character:show", args=[pk]))


@require_POST
@verified_account
def remove_relshops(request, rel_model: type[RelShop]):
    char = None

    for pk in request.POST.getlist("rel_pk", []):
        if not char: char = get_object_or_404(rel_model.objects.select_related("char"), pk=pk).char
        remove_relshop(request, rel_model, pk)
    return redirect(reverse("character:show", args=[char.pk])) if char else redirect("character:index")



@require_POST
@verified_account
def remove_relshop(request, rel_model: type[RelShop], pk: int):

    validation_res = validate_RelModel(request, rel_model, pk)
    if validation_res["error"]:
        messages.error(request, validation_res["error"])
        return redirect("character:index")

    rel_shop = validation_res["rel"]
    # don't allow if it still has upgrades in slots
    if rel_model != RelRamsch and rel_shop.item._meta.model in shopmodel_upgrade_list and rel_shop.upgradeslot_set.exists():
        messages.error(request, f"Da hängen noch Upgrades dran! Wenn du fortfahren willst, nehme vorher alle Upgrades aus den Slots.")
        return redirect(reverse("character:relitem_upgrade_detail", args=[rel_model, pk]))


    char = rel_shop.char
    item_name = rel_shop.item.name if rel_model != RelRamsch else rel_shop.item
    item = rel_shop.item._meta.model.objects.annotate_price().get(pk=rel_shop.item.pk) if rel_model != RelRamsch else rel_shop.item

    # remove item
    rel_shop.delete()

    if "sell" in request.POST:
        # get sell price
        price = 0
        if rel_model != RelRamsch:
            # 40% of cheapest price
            price = item.sell_price()

        # receive money
        card = char.card
        card.money += price
        card.save(update_fields=["money"])

        Transaction.objects.create(receiver=card, amount=price, reason=f"verkaufe 1x {item_name}")

        # log transaction
        Log.objects.create(
            spieler=request.spieler,
            char=char,
            art="w", # Inventar-Item verbraucht
            kosten=f"Erlös: {price:n} Drachmen",
            notizen=f"1x {item_name}",
        )
        messages.success(request, f'Du hast "{item_name}" für {price:n} Dr. verkauft')

    if "use" in request.POST:
        # log usage
        Log.objects.create(
            spieler=request.spieler,
            char=char,
            art="j", # Inventar-Item verbraucht
            kosten="",
            notizen=f"1x {item_name}",
        )
        messages.success(request, f'Du hast "{item_name}" verbraucht')

    return redirect(reverse("character:show", args=[char.pk]))


@require_POST
@verified_account
def save_story_notes(request, pk):
    # assert user requesting to add an item
    char = get_object_or_404(Charakter, pk=pk)
    if not request.user.has_perm(CustomPermission.SPIELLEITUNG.value) and char.eigentümer != request.spieler:
        return JsonResponse({"message": "Es ist nicht dein Charakter, dessen Notizen du speichern willst."}, status=418)

    form = StoryNotesForm(request.POST, instance=char.currentstory)
    form.full_clean()
    if not form.is_valid():
        return JsonResponse({"message": "Notizen speichern ist fehlgeschlagen."}, status=418)

    form.save()

    return JsonResponse({}, status=200)


@require_POST
@verified_account
def save_item_notizen(request, relshop_model, pk):
    # assert user requesting to add an item
    Model = apps.get_model('character', relshop_model)
    relshop = get_object_or_404(Model.objects.prefetch_related("char"), pk=pk)
    char = relshop.char
    if not request.user.has_perm(CustomPermission.SPIELLEITUNG.value) and char.eigentümer != request.spieler:
        return JsonResponse({"message": "Es ist nicht dein Charakter, dessen Notizen du speichern willst."}, status=418)

    form = ItemNotesForm(request.POST, instance=relshop)
    form.full_clean()
    if not form.is_valid():
        return JsonResponse({"message": "Notizen speichern ist fehlgeschlagen."}, status=418)

    form.save()
    return JsonResponse({}, status=200)


class CreateCharacterView(VerifiedAccountMixin, CopiesCharsMixin, CreateView):
    redirect_to = "character:index"

    model = Charakter
    template_name = "character/create_character.html"
    form_class = CharacterForm
    success_url = None

    def get_formsets_for_context(self):
        formsets = {
            "attribute": AttributFormSet,
            "fertigkeiten": FertigkeitFormSet,
            "gruppen": GruppenFormSet,
            "affektivitäten": AffektivitätenFormSet,
            "klassen": KlassenFormSet,
            "klassen_fähigkeiten": KlassenAbilityFormSet,
            "spezialfertigkeiten": SpezialfertigkeitenFormSet,
            "wissensfertigkeiten": WissensfertigkeitenFormSet,
            "gfs_fähigkeiten": GfsAbilityFormSet,
            "vorteile": VorteilFormSet,
            "nachteile": NachteilFormSet,
            "talente": TalentFormSet,

            # shop
            "items": ShopItemFormSet,
            "nahkampfwaffen": ShopNahkampfwaffeFormSet,
            "munition": ShopMunitionFormSet,
            "fernkampfwaffen": ShopFernkampfwaffeFormSet,
            "magischeAusrüstung": ShopMagAusrüstungFormSet,
            "rituale_runen": ShopRitualRuneFormSet,
            "rüstungen": ShopRüstungFormSet,
            "technik": ShopTechnikFormSet,
            "fahrzeuge": ShopFahrzeugFormSet,
            "einbauten": ShopEinbauteFormSet,
            "zauber": ShopZauberFormSet,
            "begleiter": ShopBegleiterFormSet,
            "engelsroboter": ShopEngelsroboterFormSet,

        }
        return {k: v(self.request.POST) if self.request.POST else v() for k, v in formsets.items()}

    def get_context_data(self, **kwargs: Any) -> Dict[str, Any]:
        return super().get_context_data(
            **kwargs,
            topic = "Charakter nachtragen",
            app_index = "Charaktere",
            app_index_url=reverse("character:index"),
            **self.get_formsets_for_context(),
        )

    def get(self, request, *args, **kwargs):
        messages.info(request, "Felder, die auf '_fix' enden sind erstmal leer (nicht 0, sondern leer!). Sie sind für Fixwerte gedacht, z.B. 0 auf 'konzentration_fix' bei Nachteil Insomnie.")
        return super().get(request, *args, **kwargs)


    def form_valid(self, form):
        context = self.get_formsets_for_context()

        with transaction.atomic():
            # Has errors?
            invalid_formsets = ["form"] if not form.is_valid() else []
            non_form_errors = ""
            for formset in context.values():
                if not formset.is_valid():
                    invalid_formsets.append(formset.prefix)

                    nonform = formset.non_form_errors() or ""
                    if nonform:
                        non_form_errors += f"<p>{formset.prefix}: {nonform}</p>"

            # render form with errors
            if invalid_formsets:
                messages.error(self.request, f"Fehler sind aufgetreten in: {', '.join(invalid_formsets)}")
                if non_form_errors: messages.error(self.request, format_html(non_form_errors))

                return render(self.request, self.template_name, {**self.get_context_data(), **context})


            messages.success(self.request, "Charakter ist nun übernommen")
            # create char in db
            self.object = form.save(commit=False)
            self.object.eigentümer = self.request.spieler
            self.object.in_erstellung = False
            self.object.ep_stufe_in_progress = self.object.ep_stufe
            self.object.processing_notes = {
                "creation": "manuell online nachgetragen",
                "effect_signals": "ignore" # do not create RelEffect instances in effect.signals.apply_effect_on_rel_relation()
            }
            self.object.save()
            # create related objects in db
            for formset in context.values():
                formset.instance = self.object
                formset.save()
            card = Card.objects.create(char=self.object, money=form.cleaned_data["geld"], active=True)
            Transaction.objects.create(receiver=card, amount=card.money, reason="Nachtrag Kapital")

            del self.object.processing_notes["effect_signals"]
            # add missing Attribute, Fertigkeiten, Gruppen. Would be called automatically,
            # but we had to create explicitly named attrs, ferts, gruppen first. Fill up missing ones with character.signals.init_character()
            self.object.save()


        # redirect to the supplied URL.
        return HttpResponseRedirect(self.get_success_url())


    def get_success_url(self):
        return reverse('character:show', kwargs={'pk': self.object.pk})


class OrganizeInventoryView(VerifiedAccountMixin, DetailView):
    template_name = "character/organize_inventory.html"
    model = Charakter
    context_object_name = "object"

    def get_context_data(self, *args, **kwargs):
        items = self.get_items()

        return super().get_context_data(
            *args, **kwargs,
            csrf_token=get_token(self.request),
            items={loc: [i for i in items if i.location == loc] for loc, _ in item_location_enum},

            topic = "Inventar organisieren",
            app_index = self.object.name,
            app_index_url = reverse("character:show", args=[self.object.pk]),
        )

    def get_items(self):
        RelModels = [*[apps.get_model("character", f"Rel{Model._meta.model_name}") for Model in shopmodel_list], RelRamsch]
        objects = [rel_item for RelModel in RelModels for rel_item in self.get_item_qs(model=RelModel, char=self.object)]
        objects = sorted(objects, key=lambda o: (o.location, o.item if o._meta.model == RelRamsch else o.item.name))
        return objects

    def get_item_qs(self, model: type[RelShop] or RelRamsch, char: Charakter) -> QuerySet[type[RelShop] or RelRamsch]:
        """ uses model to return the url to a template as string to use for rendering an item in a list """

        # get template
        model_name = model._meta.model_name[3:]
        template = 'character/relitem_list_item/default.html'
        try:
            TemplateLoader.get_template(f'character/relitem_list_item/{model_name}.html')
            template = f'character/relitem_list_item/{model_name}.html'
        except TemplateDoesNotExist:
            pass

        # form queryset
        qs = model.objects.select_related("char").filter(char=char)\
            .annotate(
                template = Value(template),     # needed to render this item nicely
                model_name = Value(model_name),
                model_verbose_name = Value(apps.get_model("shop", model_name)._meta.verbose_name if model != RelRamsch else "Ramsch"),
            )
        if model_name in [m._meta.model_name for m in shopmodel_upgrade_list]:
            qs = qs.annotate(
                num_slots = Coalesce(SumSubquery(apps.get_model("shop", f"slot{model_name}").objects.filter(Q(item=OuterRef("item__pk"))), "num"), 0),
                num_used_slots = Coalesce(CountSubquery(apps.get_model("character", f"upgradeslot{model_name}").objects.filter(relitem=OuterRef("pk"))), 0),
            )
        if model != RelRamsch: qs = qs.select_related("item")
        else: qs = qs.annotate(is_ramsch = Value(True))
        if model == RelFernkampfwaffe: qs = qs.prefetch_related("item__munition")
        return qs.order_by("item", "-notizen")

    def get_relitems_of_post(self, form_ids) -> list[QuerySet[RelShop]]:
        by_model = {}
        for id in form_ids:
            model, id = id.split("-")
            by_model[model] = [*(by_model[model] if model in by_model else []), id]

        res = []
        for model_name, pks in by_model.items():
            RelModel = apps.get_model("character", model_name)
            res.append(RelModel.objects.filter(pk__in=pks, char=self.get_object()))

        return res

    def post(self, *args, **kwargs):
        self.object = self.get_object()

        # collect relitems with influence on releffects here
        active_effect_shopitem_sources = {
            "begleiter": [],
            "magische_ausrüstung": [],
            "rüstung": [],
            "einbaute": [],
        }

        for loc_letter, _ in item_location_enum:
            form_ids = [id for id in self.request.POST.get(loc_letter, '').split(",") if id]
            qs_list = self.get_relitems_of_post(form_ids)

            for qs in qs_list:
                # prepare sources for releffects
                shop_modelname = qs.model._meta.model_name[3:]
                if loc_letter == "a" and shop_modelname in active_effect_shopitem_sources:
                    item_pks = qs.values_list("item__pk", flat=True).distinct()
                    active_effect_shopitem_sources[shop_modelname] = item_pks

                # update location on relitems
                qs.exclude(location=loc_letter).update(location=loc_letter)

        # (de)activate Effects
        active_releffect_qs = self.object.releffect_set.filter(
            Q(effect__source_shopBegleiter__in=active_effect_shopitem_sources["begleiter"]) |
            Q(effect__source_shopMagischeAusrüstung__in=active_effect_shopitem_sources["magische_ausrüstung"]) |
            Q(effect__source_shopRüstung__in=active_effect_shopitem_sources["rüstung"]) |
            Q(effect__source_shopEinbaute__in=active_effect_shopitem_sources["einbaute"])
        )[:]

        inactive_releffect_qs = self.object.releffect_set.exclude(
            Q(effect__source_shopBegleiter=None) &
            Q(effect__source_shopMagischeAusrüstung=None) &
            Q(effect__source_shopRüstung=None) &
            Q(effect__source_shopEinbaute=None)
        ).exclude(pk__in=active_releffect_qs.values_list("pk", flat=True))

        # .. same for Upgrades. They are more complex
        subqs = {}
        for Model in shopmodel_upgrade_list:
            model_name = Model._meta.model_name
            UpgradeSlot = apps.get_model("character", f"upgradeslot{model_name}")
            subqs[f"active_items_{model_name}"] = CountSubquery(UpgradeSlot.objects.filter(relitem__char=self.object, upgrade=OuterRef('effect__source_Upgrade'), relitem__location='a'))

        upgrade_releffect_qs = RelEffect.objects.exclude(effect__source_Upgrade=None).annotate(
            **subqs,
            active_num=reduce(add, [Coalesce(F(f), Value(0)) for f in subqs.keys()], Value(0)),
            active_location=Case(When(active_num__gt=0, then=True), default=False),
            
        ).exclude(is_active=F("active_location"))


        # de-/activate changed RelEffects, depending on lication of relitem that has the effect.
        with transaction.atomic():
            for releffect in active_releffect_qs:
                if releffect.is_active: continue
                releffect.activate()
            for releffect in inactive_releffect_qs:
                if not releffect.is_active: continue
                releffect.deactivate()
            for releffect in upgrade_releffect_qs:
                if releffect.is_active: releffect.deactivate()
                else: releffect.activate()

        # done.
        return redirect(reverse("character:organize_inventory", args=[self.get_object().pk]))


class EditUpgrades(VerifiedAccountMixin, SpielleitungOnlyMixin, TemplateView):
    model = Charakter
    template_name = "character/edit_upgrades.html"

    def setup(self, request, *args, **kwargs):
        res = super().setup(request, *args, **kwargs)
        self.object = Charakter.objects.get(pk=self.kwargs["pk"])
        return res

    def get_forms(self, item, data=None) -> list[RelUpgradeForm, BaseInlineFormSet, list[BaseInlineFormSet]]:
        model_name = item._meta.model_name  # model_name of BaseShop instance belonging to item

        RelUpgrade = apps.get_model("character", f"relupgrade{model_name}")
        relUpgrade, _ = RelUpgrade.objects.get_or_create(item=item, char=self.object)

        OwnUpgrade = apps.get_model("character", f"ownupgrade{model_name}")
        OwnUpgradeFormSet = inlineformset_factory(RelUpgrade, OwnUpgrade, form=get_OwnUpgradeForm(OwnUpgrade), extra=1)

        upgradeslotformsets = []

        # prep UpgradeSlotFormSet
        RelItem = apps.get_model("character", f"rel{model_name}")
        UpgradeSlot = apps.get_model("character", f"upgradeslot{model_name}")
        UpgradeSlotFormSet = inlineformset_factory(RelItem, UpgradeSlot, form=get_UpgradeSlotForm(UpgradeSlot), extra=1)
        for relitem in getattr(item, f"rel{model_name}_set").prefetch_related("item__slots__tag", "upgradeslot_set__upgrade", "upgradeslot_set__slot__tag").filter(char=self.object):
            upgradeslotformsets.append(UpgradeSlotFormSet(data=data, instance=relitem, queryset=relitem.upgradeslot_set.select_related("slot", "upgrade", "relitem__item"), prefix=f"upgradeslot-{model_name}-{relitem.pk}"))


        # important things to build up and validate
        return [
            RelUpgradeForm(model=RelUpgrade, data=data, instance=relUpgrade, prefix=f"relupgrade-{model_name}-{item.pk}"),
            OwnUpgradeFormSet(data=data, instance=relUpgrade, queryset=relUpgrade.own_upgrades.select_related("upgrade", f"relUpgrade__item"), prefix=f"ownupgrade-{model_name}-{item.pk}"),
            upgradeslotformsets,
        ]


    def get_context_data(self, relUpgradeForm=None, ownUpgradeFormSet=None, upgradeSlotFormSets=None, *args, **kwargs):
        formsets = []
        for m in shopmodel_upgrade_list:

            model_name = m._meta.model_name

            item_qs = m.objects.prefetch_related(f"rel{model_name}_set", f"relupgrade{model_name}_set")\
                .filter(Q(**{f"rel{model_name}__char": self.object}) | Q(**{f"relupgrade{model_name}__char": self.object}))\
                .distinct()

            data = []
            for item in item_qs:
                if not relUpgradeForm or relUpgradeForm.instance.item != item:
                    relUpgradeForm, ownUpgradeFormSet, upgradeSlotFormSets = self.get_forms(item)

                data.append({
                    "item": item,
                    "post_link": reverse("character:upgrades_post", args=[self.object.pk, m, item.pk]),
                    "relUpgradeForm": relUpgradeForm,
                    "ownUpgradeFormSet": ownUpgradeFormSet,
                    "upgradeSlotFormSets": upgradeSlotFormSets,
                })

            formsets.append({
                "modelname": m._meta.verbose_name_plural,
                "data": data,
            })


        return super().get_context_data(
			*args, **kwargs,
			topic = "Upgrades",
			app_index = self.object.name,
			app_index_url = reverse("character:show", args=[self.object.pk]),

            formsets = formsets,
        )

    def post(self, *args, **kwargs):
        item = get_object_or_404(kwargs["shop_model"], pk=kwargs["item_pk"])
        form, ownupgradeformset, upgradeslotformsets = self.get_forms(item, self.request.POST)

        # clean
        form.full_clean()
        for f in upgradeslotformsets:
            f.clean()
        ownupgradeformset.clean()

        # all valid?
        if not form.is_valid() or not ownupgradeformset.is_valid() or False in [f.is_valid() for f in upgradeslotformsets]:
            messages.error(self.request, "Etwas hat nicht geklappt :(")

            return render(self.request, self.template_name, self.get_context_data(
                relUpgradeForm=form, ownUpgradeFormSet=ownupgradeformset, upgradeSlotFormSets=upgradeslotformsets
            ))

        # check if item & char of model instances fits to the url params
        if form.instance.char != self.object or form.instance.item != item or\
            True in [f.instance.relUpgrade.char != self.object or f.instance.relUpgrade.item != item for f in ownupgradeformset.forms] or\
            True in [True in [f.instance.relitem.char != self.object or f.instance.relitem.item != item for f in fs.forms] for fs in upgradeslotformsets]:

            messages.error(self.request, f"Falscher Charakter oder falsches Item entdeckt. Lade neu")
            return redirect(reverse("character:upgrades", args=[self.object.pk]))


        # all valid for now. save everything and try the rest.
        try:
            with transaction.atomic():
                relUpgrade = form.save()
                ownUpgrades = ownupgradeformset.save()  # checks are included in checks for relUpgrade
                upgradeSlots = [(uslot, formset, i) for formset in upgradeslotformsets for i, uslot in enumerate(formset.save())]

                # check relational constraints after save
                try:
                    relUpgrade.check_custom_m2m_constraints()
                except ValidationError as e:
                    form.add_error(None, e)
                    raise AssertionError()

                for slot, formset, i in upgradeSlots:
                    try:
                        slot.check_custom_m2m_constraints()
                    except ValidationError as e:
                        formset.forms[i].add_error(None, e)
                        raise AssertionError()

        except AssertionError:
            messages.error(self.request, "Etwas hat nicht geklappt :(")

            return render(self.request, self.template_name, self.get_context_data(
                relUpgradeForm=form, ownUpgradeFormSet=ownupgradeformset, upgradeSlotFormSets=upgradeslotformsets
            ))


        # log changes
        LogEntry.objects.log_action(
            user_id=self.request.user.id,
            content_type_id=ContentType.objects.get_for_model(relUpgrade._meta.model).pk,
            object_id=relUpgrade.id,
            object_repr=relUpgrade.__str__(),
            action_flag=CHANGE
        )

        messages.success(self.request, f"Speichern von {item} hat geklappt")
        return redirect(reverse("character:upgrades", args=[self.object.pk]))


class RelItemUpgradeDetailView(VerifiedAccountMixin, DetailView):
    template_name = "character/relitem_upgrade.html"

    context_object_name = "object"
    object = None
    item = None

    def setup(self, request, *args, **kwargs):
        res = super().setup(request, *args, **kwargs)
        self.queryset = self.kwargs["shop_model"].objects.select_related("char__card")
        if self.kwargs["shop_model"] != RelRamsch:
            self.queryset = self.queryset.select_related("item__firma")

        self.get_object()
        if self.queryset.model != RelRamsch: self.item = get_object_or_404(self.get_item_queryset(), pk=self.object.item.pk)

        return res

    def get_item_queryset(self):
        Model = self.object.item._meta.model
        qs = Model.objects.select_related("firma").annotate_price()
        if Model == RelFernkampfwaffe:
            qs = qs.annotate_schaden()
        try:
            Model._meta.get_field("fertigkeit")
            qs = qs.prefetch_related("fertigkeit")
        except FieldDoesNotExist:
            pass
        return qs

    def get_object(self, *args, **kwargs):
        if not self.object: self.object = get_object_or_404(self.queryset or self.model, pk=self.kwargs["pk"])
        return self.object

    def get_table_fields(self):
        if self.queryset.model == RelRamsch: return []

        upgrades = {}
        if self.queryset.model.item.field.related_model in shopmodel_upgrade_list:
            for slot in self.object.upgradeslot_set.prefetch_related("upgrade").all():
                if slot.upgrade.influenced_field:

                    name = slot.upgrade.influenced_field

                    value = slot.upgrade.field_value
                    if upgrade_modifications[name]["type"] == "int": value = int(value)
                    if upgrade_modifications[name]["type"] == "float": value = float(value)

                    if name not in upgrades: upgrades[name] = value
                    else: upgrades[name] += f" + {value}" if upgrade_modifications[name]["type"] in ["char", "icon"] else value

                if slot.upgrade.manaverbrauch: upgrades["manaverbrauch"] = upgrades.get("manaverbrauch", 0) + slot.upgrade.manaverbrauch

        excluded_types = [ManyToManyRel, ManyToOneRel, ManyToManyField, OneToOneRel]
        excluded_fields = ["pk", "id", "ab_stufe", "icon", "name", "beschreibung", "frei_editierbar", "verfügbarkeit", "firma", "price", "has_implementation", "minecraft_mod_id"]

        # collect the fileds and calc their values
        field_list = []
        item_fields = [field for field in self.item._meta.get_fields() if type(field) not in excluded_types and field.name not in excluded_fields]
        for field in item_fields:
            name = field.verbose_name or field.name
            value = getattr(self.item, f"get_{field.name}_display")() if field.choices else getattr(self.item, field.name)

            if field.name in upgrades:
                value = f"{value} (+ {upgrades[field.name]})" if upgrade_modifications[field.name]["mode"] == "append" else format_html(f"<s>{value}</s> (stattdessen {upgrades[field.name]})")

            field_list.append({"name": name, "value": value})

        # add fields of upgrades that are not in the original object
        for fieldname, upgrade in upgrades.items():
            if fieldname in [f.name for f in item_fields]: continue
            field_list.append({"name": fieldname, "value": f"(+ {upgrade})"}) if upgrade_modifications[fieldname]["mode"] == "append" else upgrade
        
        return field_list

    def get_context_data(self, *args, **kwargs):
        context = super().get_context_data(
            *args, **kwargs,
            table_fields=self.get_table_fields(),
            csrf_token=get_token(self.request),
            shop_url = reverse('shop:detail', args=[self.item._meta.model, self.item.pk]) if self.queryset.model != RelRamsch else '',
            rm_item_url = reverse('character:remove_item', args=[self.object._meta.model, self.object.pk]),

            topic = self.object.item.name if self.queryset.model != RelRamsch else self.object.item,
            model_name = self.queryset.model._meta.model_name,
            app_index = self.object.char.name,
            app_index_url = reverse("character:show", args=[self.object.char.pk]),
        )
        context["object"] = self.item if self.queryset.model != RelRamsch else {"name": self.object.item, "icon": self.object.icon}
        context["rel"] = self.object

        if ("name_form" not in context or not context["name_form"]) and self.queryset.model == RelRamsch:
            context["name_form"] = RelRamschNameForm(instance=self.object, prefix="name")

        if "notizen_form" not in context:
            context["notizen_form"] = get_RelShopNotizenForm(self.queryset.model)(instance=self.object, prefix="notizen")

        # slots & upgrades (not in every model)
        if self.item and self.item._meta.model in shopmodel_upgrade_list:
            Shop_modelname = self.item._meta.model_name
            Slot = apps.get_model("shop", f"slot{Shop_modelname}")
            UpgradeSlot = apps.get_model("character", f"upgradeslot{Shop_modelname}")
            relUpgrade, _ = apps.get_model("character", f"relupgrade{Shop_modelname}").objects.get_or_create(char=self.object.char, item=self.item)

            # get points
            context["upgrade_points"] = relUpgrade.points + (self.object.char.zauber_upgrade_points if self.item._meta.model == Zauber else 0)

            # get urls to handle upgrades
            context["buy_upgrade_url"] = reverse('character:buy_upgrade', args=[self.queryset.model, self.object.pk])
            context["sell_upgrade_url"] = reverse('character:sell_upgrade', args=[self.queryset.model, self.object.pk])
            context["attach_upgrade_url"] = reverse('character:attach_upgrade', args=[self.queryset.model, self.object.pk])
            context["unattach_upgrade_url"] = reverse('character:unattach_upgrade', args=[self.queryset.model, self.object.pk])

            # gather upgrades
            context["upgrades"] = self.item.possible_upgrades.select_related("tag", "prerequisite")\
                .annotate(
                    choosable = Case(When(Q(pk__in=relUpgrade.get_choosable_Upgrades()) & Q(price__lte=self.object.char.geld), then=Value(context["upgrade_points"] > 0)), default=Value(False)),
                ).order_by("-choosable", "tag__name", "name")
            context["owned_upgrades"] = Upgrade.objects\
                .filter(Q(**{f"ownupgrade{Shop_modelname}__in": relUpgrade.own_upgrades.values_list("pk", flat=True)}))\
                .annotate(
                    num = Subquery(relUpgrade.own_upgrades.filter(upgrade=OuterRef("pk")).values("num")[:1]),
                )\
                .order_by("tag__name", "name")

            # gather slots (with associated upgrades)
            slots = Slot.objects.filter(item=self.item).prefetch_related("tag").annotate(
                num_tags = Count("tag"),
                tags = ConcatSubquery(Tag.objects.filter(Q(**{f"slot{Shop_modelname}": OuterRef("pk")})).values("pk")),
                upgrades = ConcatSubquery(UpgradeSlot.objects.filter(relitem=self.object, slot=OuterRef("pk")).values("upgrade")),
            ).values("pk", "num", "tags", "tagnames", "num_tags", "upgrades")
            all_tags = Tag.objects.all()

            # fill pks of Tag, Upgrade with the whole object
            for slot in slots:
                upgrade_pks = [int(pk) for pk in (slot["upgrades"] or "").split(",")] if slot["upgrades"] else []
                slot["upgrades"] = [u for u in context["upgrades"] if u.pk in upgrade_pks]
                
                tag_pks = [int(pk) for pk in (slot["tags"] or "").split(",")] if slot["tags"] else []
                slot["tags"] = [t for t in all_tags if t.pk in tag_pks]
                slot["compatible_upgrades"] = context["owned_upgrades"].filter(Q(tag__in=slot["tags"]) & ~Q(pk__in=upgrade_pks))

            context["slots"] = slots

        return context

    def post(self, *args, **kwargs):

        # notizen
        notizen_form = None
        if any(k.startswith("notizen-") for k in self.request.POST):
            notizen_form = get_RelShopNotizenForm(self.queryset.model)(data=self.request.POST, instance=self.object, prefix="notizen")
            notizen_form.full_clean()

            if notizen_form.is_valid():
                notizen_form.save()
            else:
                messages.error(self.request, "Beim Speichern der Notizen ist etwas schief gelaufen")

        # item name for RelRamsch
        name_form = None
        if self.queryset.model == RelRamsch and any(k.startswith("name-") for k in self.request.POST):
            name_form = RelRamschNameForm(data=self.request.POST, files=self.request.FILES, instance=self.object, prefix="name")
            name_form.full_clean()

            if name_form.is_valid():
                name_form.save()
            else:
                messages.error(self.request, "Beim Speichern der Notizen ist etwas schief gelaufen")

        if (not notizen_form or notizen_form.is_valid()) and (not name_form or name_form.is_valid()):
            return redirect(self.request.build_absolute_uri())
        return render(self.request, self.template_name, self.get_context_data(notizen_form=notizen_form, name_form=name_form))


@require_POST
@verified_account
def buy_upgrade(request, rel_model: type[RelShop], pk: int):
    redirect_response = redirect(reverse("character:relitem_upgrade_detail", args=[rel_model, pk]))

    if rel_model == RelRamsch or rel_model.item.field.related_model not in shopmodel_upgrade_list:
        messages.error(request, "Dafür gibt es keine Upgrades.")
        return redirect_response

    validation_res = validate_RelModel(request, rel_model, pk)
    if validation_res["error"]:
        messages.error(request, validation_res["error"])
        return redirect("character:index")

    rel_shop = validation_res["rel"]
    upgrade = get_object_or_404(Upgrade, pk=request.POST.get("upgrade_pk"))
    relUpgrade, _ = apps.get_model("character", f"relupgrade{rel_model._meta.model_name[3:]}").objects.get_or_create(char=rel_shop.char, item=rel_shop.item)

    # use general zauber points
    if relUpgrade.points < 1 and rel_model != RelZauber or (relUpgrade.points + rel_shop.char.zauber_upgrade_points) < 1:
        messages.error(request, "Du hast nicht genug Punkte, um das Upgrade zu kaufen.")
        return redirect_response

    if not relUpgrade.get_choosable_Upgrades().filter(pk=upgrade.pk).exists():
        messages.error(request, "Du kannst das Upgrade nicht kaufen.")
        return redirect_response

    # pay 1 point
    if relUpgrade.points < 1:
        rel_shop.char.zauber_upgrade_points -= 1
        rel_shop.char.save(update_fields=["zauber_upgrade_points"])
    else:
        relUpgrade.points -= 1
        relUpgrade.save(update_fields=["points"])

    # pay money
    char_card, _ = Card.objects.get_or_create(char=rel_shop.char, active=True)
    char_card.money -= upgrade.price
    char_card.save(update_fields=["money"])

    spielleitung_spieler = get_object_or_404(Spieler, user__username__startswith="spielleit")
    firma_card, _ = Card.objects.get_or_create(name=rel_shop.item.firma.name, spieler=spielleitung_spieler)
    firma_card.money += upgrade.price
    firma_card.save(update_fields=["money"])

    # log money transaction
    Transaction.objects.create(sender=char_card, receiver=firma_card, amount=upgrade.price, reason=f"kaufe Upgrade '{upgrade.name}' für {rel_shop.item}")

    # add upgrade
    own_upgrades = relUpgrade.own_upgrades.filter(upgrade=upgrade).first()
    if own_upgrades:
        own_upgrades.num += 1
        own_upgrades.save(update_fields=["num"])
    else:
        relUpgrade.own_upgrades.create(relUpgrade=relUpgrade, upgrade=upgrade)

    # log buying upgrade
    Log.objects.create(art="U", spieler=request.spieler, char=rel_shop.char, notizen=f"'{upgrade.name}' für {rel_shop.item}", kosten=f"1 Upgradepunkt, {render_number(upgrade.price)} Drachmen")

    messages.success(request, f"Upgrade '{upgrade.name}' gekauft.")
    return redirect_response


@require_POST
@verified_account
def sell_upgrade(request, rel_model: type[RelShop], pk: int):
    redirect_response = redirect(reverse("character:relitem_upgrade_detail", args=[rel_model, pk]))

    if rel_model == RelRamsch or rel_model.item.field.related_model not in shopmodel_upgrade_list:
        messages.error(request, "Dafür gibt es keine Upgrades.")
        return redirect_response

    validation_res = validate_RelModel(request, rel_model, pk)
    if validation_res["error"]:
        messages.error(request, validation_res["error"])
        return redirect("character:index")

    rel_shop = validation_res["rel"]
    upgrade = get_object_or_404(Upgrade, pk=request.POST.get("upgrade_pk"))
    relUpgrade, _ = apps.get_model("character", f"relupgrade{rel_model._meta.model_name[3:]}").objects.get_or_create(char=rel_shop.char, item=rel_shop.item)

    own_upgrades = relUpgrade.own_upgrades.filter(upgrade=upgrade).first()
    if not own_upgrades or own_upgrades.num < 1:
        messages.error(request, f"Das Upgrade besitzt du gar nicht.")
        return redirect_response


    # remove upgrade
    if own_upgrades.num == 1: own_upgrades.delete()
    else:
        own_upgrades.num -= 1
        own_upgrades.save(update_fields=["num"])

    price = upgrade.sell_price() # sell price

    # get money
    char_card, _ = Card.objects.get_or_create(char=rel_shop.char, active=True)
    char_card.money += price
    char_card.save(update_fields=["money"])

    spielleitung_spieler = get_object_or_404(Spieler, user__username__startswith="spielleit")
    firma_card, _ = Card.objects.get_or_create(name=rel_shop.item.firma.name, spieler=spielleitung_spieler)
    firma_card.money -= price
    firma_card.save(update_fields=["money"])

    # log money transaction
    Transaction.objects.create(sender=firma_card, receiver=char_card, amount=price, reason=f"verkaufe Upgrade '{upgrade.name}' für {rel_shop.item}")

    # log selling upgrade
    Log.objects.create(art="S", spieler=request.spieler, char=rel_shop.char, notizen=f"'{upgrade.name}' für {rel_shop.item}", kosten=f"{render_number(price)} Drachmen")

    messages.success(request, f"Upgrade '{upgrade.name}' verkauft.")
    return redirect_response


@require_POST
@verified_account
def unattach_upgrade(request, rel_model: type[RelShop], pk: int):
    redirect_response = redirect(reverse("character:relitem_upgrade_detail", args=[rel_model, pk]))

    if rel_model == RelRamsch or rel_model.item.field.related_model not in shopmodel_upgrade_list:
        messages.error(request, "Dafür gibt es keine Upgrades.")
        return redirect_response

    validation_res = validate_RelModel(request, rel_model, pk)
    if validation_res["error"]:
        messages.error(request, validation_res["error"])
        return redirect("character:index")

    rel_shop = validation_res["rel"]
    upgrade_slot = get_object_or_404(rel_shop.upgradeslot_set.select_related("upgrade"), upgrade__pk=request.POST.get("upgrade_pk"), slot__pk=request.POST.get("slot_pk"))
    relUpgrade, _ = apps.get_model("character", f"relupgrade{rel_model._meta.model_name[3:]}").objects.get_or_create(char=rel_shop.char, item=rel_shop.item)

    own_upgrades = relUpgrade.own_upgrades.filter(upgrade=upgrade_slot.upgrade).first()
    if not own_upgrades:
        relUpgrade.own_upgrades.create(relUpgrade=relUpgrade, upgrade=upgrade_slot.upgrade)
    else:
        own_upgrades.num += 1
        own_upgrades.save(update_fields=["num"])


    # remove upgrade_slot
    upgrade_slot.delete()

    messages.success(request, f"Upgrade verschoben.")
    return redirect_response


@require_POST
@verified_account
def attach_upgrade(request, rel_model: type[RelShop], pk: int):
    redirect_response = redirect(reverse("character:relitem_upgrade_detail", args=[rel_model, pk]))

    if rel_model == RelRamsch or rel_model.item.field.related_model not in shopmodel_upgrade_list:
        messages.error(request, "Dafür gibt es keine Upgrades.")
        return redirect_response

    validation_res = validate_RelModel(request, rel_model, pk)
    if validation_res["error"]:
        messages.error(request, validation_res["error"])
        return redirect("character:index")

    # check upgrade duplicate at relItem
    rel_shop = validation_res["rel"]
    if rel_shop.upgradeslot_set.select_related("upgrade").filter(upgrade__pk=request.POST.get("upgrade_pk")).exists():
        messages.error(request, "Das Upgrade ist bereits eingebaut, noch einmal geht nicht")
        return redirect_response

    slot = get_object_or_404(apps.get_model("shop", f"slot{rel_model._meta.model_name[3:]}"), pk=request.POST.get("slot_pk"))
    upgrade = get_object_or_404(Upgrade, pk=request.POST.get("upgrade_pk"))
    relUpgrade, _ = apps.get_model("character", f"relupgrade{rel_model._meta.model_name[3:]}").objects.get_or_create(char=rel_shop.char, item=rel_shop.item)
    own_upgrades = relUpgrade.own_upgrades.filter(upgrade=upgrade).first()

    # unattached uprade owned?
    if not own_upgrades or own_upgrades.num < 1:
        messages.error(request, f"Das Upgrade besitzt du gar nicht.")
        return redirect_response

    # check for matching tags
    if not slot.tag.filter(pk=upgrade.tag.pk).exists():
        messages.error(request, "Das Upgrade hat nicht das richtige Tag für den Slot.")
        return redirect_response

    # move upgrade
    if own_upgrades.num == 1: own_upgrades.delete()
    else:
        own_upgrades.num -= 1
        own_upgrades.save(update_fields=["num"])

    rel_shop.upgradeslot_set.create(upgrade=upgrade, relitem=rel_shop, slot=slot)

    # finish
    messages.success(request, f"Upgrade verschoben.")
    return redirect_response
