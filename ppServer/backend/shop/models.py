from django.utils.timezone import make_aware
from datetime import datetime

from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import  F, Case, Exists, IntegerField, Subquery, Value,  OuterRef, Q, QuerySet, When
from django.db.models.functions import Cast, Coalesce, Concat

from django_resized import ResizedImageField

from core.utils import ConcatSubquery, ChoicesLabelCase, ProductSubquery, display_value

from . import enums


# Firma
class Firma(models.Model):
    class Meta:
        ordering = ['name']
        verbose_name = "Firma"
        verbose_name_plural = "Firmen"

    icon = ResizedImageField(size=[1024, 1024], null=True, blank=True)
    name = models.CharField(max_length=50, default='')
    beschreibung = models.TextField(max_length=1000, default='', blank=True)

    def __str__(self):
        return self.name


class ShopCategory(models.Model):
    kategorie = models.CharField(max_length=1, choices=enums.category_enum, null=False, blank=False, default=enums.category_enum[0][0], unique=True)

    def __str__(self):
        return self.get_kategorie_display()

class Timespan(models.Model):
    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(Q(start=None) & ~Q(end=None)) | ~Q(start=None),
                name="at least one of start or end set for Timespan",
                violation_error_message="Mindestens Start- oder Endzeitpunkt muss angegeben werden"
            ),
        ]

    start = models.DateTimeField(null=True, blank=True)
    end = models.DateTimeField(null=True, blank=True)
    modifier = models.ForeignKey("Modifier", on_delete=models.CASCADE)


class Modifier(models.Model):

    class Meta:
        ordering = ['discount']
        verbose_name = "Modifier"
        verbose_name_plural = "Modifier"

    discount = models.SmallIntegerField(default=0, help_text="Discount in %. Kein Discount sind 0%, also '0', 30% günstiger als Normalpreis ist '30'.")

    firmen = models.ManyToManyField("Firma")
    kategorien = models.ManyToManyField(ShopCategory)

    class AnnotateActiveManager(models.Manager):
        def get_queryset(self) -> QuerySet:
            """ adds 'active' field """
            now = make_aware(datetime.now())

            return super().get_queryset().annotate(
                active = Exists(Timespan.objects.filter(modifier=OuterRef("pk")).filter((Q(start=None) | Q(start__lte=now)) & (Q(end=None) | Q(end__gte=now)))),
                firmen_names = ConcatSubquery(Firma.objects.filter(modifier=OuterRef("pk")).values("name")),
                kategory_names = ConcatSubquery(ShopCategory.objects.filter(modifier=OuterRef("pk")).annotate(cat=display_value(enums.category_enum, 'kategorie')).values("cat")),
            )
    objects = AnnotateActiveManager()

    def __str__(self):
        return f"{self.discount}% ({self.firmen_names})({self.kategory_names})"


class Discount(models.Model):
    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(Q(start=None) & ~Q(end=None)) | ~Q(start=None),
                name="at least one of start or end set for Discount",
                violation_error_message="Mindestens Start- oder Endzeitpunkt muss angegeben werden"
            ),
        ]

    start = models.DateTimeField(null=True, blank=True)
    end = models.DateTimeField(null=True, blank=True)

    discount = models.PositiveSmallIntegerField(default=1, validators=[MinValueValidator(1)], help_text="Discount in %. Kein Discount sind 0%, also '0', 30% günstiger als Normalpreis ist '30'.")

    class AnnotateActiveManager(models.Manager):
        def get_queryset(self) -> QuerySet:
            """ adds 'active' field """
            now = make_aware(datetime.now())

            return super().get_queryset().annotate(
                active = (Q(start=None) | Q(start__lte=now)) & (Q(end=None) | Q(end__gte=now)),
            )
    objects = AnnotateActiveManager()

    def __str__(self):
        return f"{self.discount}% von {self.start or '-'} bis {self.end or '-'}"


############################################

class Tag(models.Model):
    class Meta:
        ordering = ['name']
        verbose_name = "Tag"
        verbose_name_plural = "Tags"

    icon = ResizedImageField(size=[512, 512], null=True, blank=True)
    name = models.CharField(max_length=32, unique=True)

    def __str__(self):
        return self.name

class Slot(models.Model):
    class Meta:
        abstract = True
        ordering = ['item', 'tag__name']
        verbose_name = "Slot"
        verbose_name_plural = "Slots"

    tag = models.ManyToManyField(Tag)
    num = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)], default=1)

    class PreloadManager(models.Manager):
        def get_queryset(self) -> QuerySet:
            """ adds 'tag' field """
            model_name = self.model._meta.model_name
            return super().get_queryset().prefetch_related("tag", "item").annotate(
                tagnames = ConcatSubquery(Tag.objects.filter(Q(**{model_name: OuterRef("pk")})).values("name"))
            )
    objects = PreloadManager()

    def __str__(self):
        tagnames = getattr(self, 'tagnames', None)
        if tagnames:
            return f'{self.item} hat {self.num}x {tagnames} Slots'
        return f'{self.item} hat {self.num}x Slots'


class SlotNahkampfwaffe(Slot):
    item = models.ForeignKey("Nahkampfwaffe", on_delete=models.CASCADE)

class SlotFernkampfwaffe(Slot):
    item = models.ForeignKey("Fernkampfwaffe", on_delete=models.CASCADE)

class SlotRitual_Rune(Slot):
    item = models.ForeignKey("Ritual_Rune", on_delete=models.CASCADE)

class SlotRüstung(Slot):
    item = models.ForeignKey("Rüstung", on_delete=models.CASCADE)

class SlotEinbaute(Slot):
    item = models.ForeignKey("Einbaute", on_delete=models.CASCADE)

class SlotZauber(Slot):
    item = models.ForeignKey("Zauber", on_delete=models.CASCADE)

class SlotBegleiter(Slot):
    item = models.ForeignKey("Begleiter", on_delete=models.CASCADE)


class Upgrade(models.Model):

    class Meta:
        ordering = ['name', 'tag', 'ab_stufe', 'price']
        verbose_name = "Upgrade"
        verbose_name_plural = "Upgrades"

    fields_enum = [
        ('schaden', 'Schaden'),
        ('schadensart', 'Schadensart'),
        ('dk', 'DK'),
        ('schuss', 'Schuss'),
        ('präzision', 'Präzision'),
        ('reichweite', 'Reichweite'),
        ('wirkbereich', 'Wirkbereich'),
        ('wirkdauer', 'Wirkdauer'),
        ('händigkeit', 'Händigkeit'),
        ('feuerrate', 'Feuerrate'),
        # ('manaverbrauch', 'Manaverbrauch'),
        # ('manifestverlust', 'Manifestverlust'),
        ('hp', 'HP'),
        ('schutz', 'Schutz'),
        ('damage_speciality', 'Besonderheiten bei Schadensarten'),
        ('haltbarkeit', 'Haltbarkeit'),
        ('physische_reaktion', 'physische Reaktion'),
        ('astrale_reaktion', 'astrale Reaktion'),
        ('physischer_widerstand', 'physischer Widerstand'),
        ('astraler_widerstand', 'astraler Widerstand'),
    ]

    # properties
    name = models.CharField(max_length=64)
    beschreibung = models.TextField(default='', blank=True)
    tag = models.ForeignKey(Tag, on_delete=models.SET_NULL, null=True)

    # requirements to get
    ab_stufe = models.PositiveSmallIntegerField(default=0)
    price = models.IntegerField(default=0)
    achievement_unlock = models.BooleanField(default=False, verbose_name="nur manuell von SL nach Achievement freischaltbar")
    achievement_requirement = models.TextField(default='', blank=True)

    # calc
    prerequisite = models.ForeignKey("Upgrade", related_query_name="upgrade", on_delete=models.SET_NULL, null=True, blank=True)
    influenced_field = models.CharField(max_length=64, choices=fields_enum, null=True, blank=True)
    field_value = models.TextField(default='', blank=True)
    manaverbrauch = models.IntegerField(default=0, blank=True)

    class PreloadTagManager(models.Manager):
        def get_queryset(self) -> QuerySet:
            """ adds 'tag' field """
            return super().get_queryset().select_related("tag")
    objects = PreloadTagManager()

    def __str__(self):
        return f"{self.name} #{self.tag.name} ({self.price} Dr.)"


################ Base Shop ####################

class BaseShop(models.Model):
    class Meta:
        abstract = True

    name = models.CharField(max_length=50, default='', unique=True)
    beschreibung = models.TextField(max_length=1500, default='', blank=True)
    icon = ResizedImageField(size=[1024, 1024], null=True, blank=True)

    ab_stufe = models.IntegerField(default=0, validators=[MinValueValidator(0)], blank=True)

    frei_editierbar = models.BooleanField(default=True)
    has_implementation = models.BooleanField(default=False, verbose_name="ist implementiert")

    firma = models.ForeignKey(Firma, on_delete=models.CASCADE, null=True, blank=True)
    price = models.IntegerField(null=True, blank=True)
    discounts = models.ManyToManyField(Discount)
    verfügbarkeit = models.PositiveIntegerField(default=0)

    class PriceQuerySet(QuerySet):

        def annotate_price(self):
            """ annotates with curr_price, discount (in %) """

            return self.annotate(
                _discounts = self._discounts(),
                special_offer = ~Q(_discounts=None),
                discount = Coalesce(F("_discounts"), self._modifiers(), Value(0)), # discount in %
                curr_price = Case(
                    # use None when price is None
                    When(price=None, then=None), default=
                    Cast((F("price") * (100 - F("discount")) / 100.0) + .5, output_field=IntegerField())
                ),
            )

        def _discounts(self):
            filter = {
                self.model._meta.model_name: OuterRef("pk"),
                "active": True,
            }
            return Coalesce(Subquery(Discount.objects.filter(**filter).order_by("-discount").values_list("discount")[:1]), None, output_field=IntegerField())
            
        def _modifiers(self):
            # get Category letter of Shop-model
            catLetter = next((letter for letter, cat in enums.category_enum if cat == self.model._meta.verbose_name_plural), '')

            qs = Modifier.objects\
                .annotate(
                    no_firma = ~Exists(Firma.objects.filter(modifier=OuterRef("pk"))),
                    no_cat = ~Exists(ShopCategory.objects.filter(modifier=OuterRef("pk"))),
                    factor = Cast((100 - F("discount")) / 100.0, output_field=models.FloatField()),
                )\
                .filter(active=True)\
                .filter(
                    # get category-specific modifiers with correct firma OR category
                    Q(firmen=OuterRef("firma")) | Q(kategorien__kategorie=catLetter) |
                    # get base modifiers (that modify everything)
                    (Q(no_firma=True) & Q(no_cat=True))
                )

            return Cast(100 - (100 * ProductSubquery(qs, "factor")), output_field=IntegerField())

    objects = PriceQuerySet().as_manager()

    def __str__(self):
        return "{} ({})".format(self.name, self._meta.verbose_name)

    def getIconUrl(self):
        return self.icon.url if self.icon else "/static/res/img/goren_logo.png"

    @staticmethod
    def getShopDisplayFields():
        return [
            "name", "beschreibung", "icon", "ab_stufe", "price",
        ]


class Item(BaseShop):
    class Meta:
        verbose_name = "Item"
        verbose_name_plural = "Items"

        ordering = ['name']

    kategorie = models.CharField(choices=enums.item_enum, max_length=2, default=enums.item_enum[0][0])

    @staticmethod
    def getShopDisplayFields():
        return super(Item, Item).getShopDisplayFields() + ["kategorie"]


class Nahkampfwaffe(BaseShop):
    class Meta:
        verbose_name = "Nahkampf-/Wurfwaffe"
        verbose_name_plural = "Nahkampf-/Wurfwaffen"

        ordering = ['name']

    bs = models.CharField(max_length=20, default=0)
    zs = models.CharField(max_length=20, default=0)
    schaden = models.CharField(max_length=64, default=0)
    dk = models.PositiveIntegerField(default=0, blank=True, null=True)
    schadensart = models.CharField(max_length=1, choices=enums.schadensart_enum, null=True, blank=True)

    reichweite = models.FloatField(default=0.0, verbose_name="Reichweite in m")
    wirkbereich = models.TextField(default='', blank=True)
    händigkeit = models.CharField(max_length=1, choices=enums.hand_enum, default='1')
    fertigkeit = models.ForeignKey('character.Fertigkeit', on_delete=models.SET_NULL, null=True, blank=True)

    slots = models.ManyToManyField(SlotNahkampfwaffe)
    possible_upgrades = models.ManyToManyField(Upgrade)

    kategorie = models.CharField(choices=enums.nahkampfwaffe_enum, max_length=2, default=enums.nahkampfwaffe_enum[0][0])

    @staticmethod
    def getShopDisplayFields():
        return super(Nahkampfwaffe, Nahkampfwaffe).getShopDisplayFields() + ["bs", "zs", "dk", "schadensart", "fertigkeit", "kategorie"]


class Munition(BaseShop):
    class Meta:
        verbose_name = "Munition"
        verbose_name_plural = "Munition"

        ordering = ['name']

    bs = models.CharField(max_length=20, default='')
    zs = models.CharField(max_length=20, default='')
    schaden = models.CharField(max_length=64, default=0)
    schadensart = models.CharField(max_length=1, choices=enums.schadensart_enum, null=True, blank=True)
    wirkbereich = models.TextField(default='', blank=True)

    def __str__(self):
        return f"{self.name} ({self.schaden if self.schaden and self.schaden != '0' else f'{self.bs}|{self.zs}'} {self.get_schadensart_display()})"

    @staticmethod
    def getShopDisplayFields():
        return super(Munition, Munition).getShopDisplayFields() + ['bs', 'zs', 'schadensart', 'wirkbereich']


class Fernkampfwaffe(BaseShop):
    class Meta:
        verbose_name = "Fernkampfwaffe"
        verbose_name_plural = "Fernkampfwaffen"

        ordering = ['name']

    schuss = models.PositiveIntegerField(default=1)
    dk = models.PositiveIntegerField(default=0, blank=True)
    präzision = models.PositiveIntegerField(default=0, blank=True)
    feuerrate = models.CharField(max_length=1, choices=enums.feuerrate_enum, default=enums.feuerrate_enum[2][0])
    reichweite = models.FloatField(default=0.0, verbose_name="Reichweite in m")
    händigkeit = models.CharField(max_length=1, choices=enums.hand_enum, default='1')

    munition = models.ManyToManyField(Munition, blank=True)

    slots = models.ManyToManyField(SlotFernkampfwaffe)
    possible_upgrades = models.ManyToManyField(Upgrade)

    fertigkeit = models.ForeignKey('character.Fertigkeit', on_delete=models.SET_NULL, null=True, blank=True)
    kategorie = models.CharField(choices=enums.fernkampfwaffe_enum, max_length=1, default=enums.fernkampfwaffe_enum[0][0])

    class SchadenQuerySet(BaseShop.PriceQuerySet):
        def annotate_schaden(self):
            """ annotates with schaden = ', '.join(<schaden> <schadensart>) of munition" """

            return self.prefetch_related("munition").annotate(
                schaden = ConcatSubquery(Munition.objects.filter(fernkampfwaffe=OuterRef("pk")).annotate(
                    art = ChoicesLabelCase('schadensart', choices=enums.schadensart_enum),
                    s = Concat(Coalesce("schaden", Value("0")), Value(" "), "art"),
                ).values("s"))
            )
    objects = SchadenQuerySet().as_manager()

    @staticmethod
    def getShopDisplayFields():
        return super(Fernkampfwaffe, Fernkampfwaffe).getShopDisplayFields() + ["fertigkeit", "dk", "präzision", "kategorie", "munition"]


class Magische_Ausrüstung(BaseShop):
    class Meta:
        verbose_name = "magische Ausrüstung"
        verbose_name_plural = "magische Ausrüstung"

        ordering = ['name']

    kategorie = models.CharField(choices=enums.magische_Ausrüstung_enum, max_length=2, default=enums.magische_Ausrüstung_enum[0][0])

    @staticmethod
    def getShopDisplayFields():
        return super(Magische_Ausrüstung, Magische_Ausrüstung).getShopDisplayFields() + ["kategorie"]

class Ritual_Rune(BaseShop):
    class Meta:
        verbose_name = "Ritual/Rune"
        verbose_name_plural = "Rituale/Runen"

        ordering = ['name']

    schaden = models.CharField(max_length=64, default=0)
    schadensart = models.CharField(max_length=1, choices=enums.schadensart_enum, null=True, blank=True)
    wirkbereich = models.TextField(default='', blank=True)

    manaverbrauch = models.CharField(max_length=100, default='', null=True, blank=True)

    slots = models.ManyToManyField(SlotRitual_Rune)
    possible_upgrades = models.ManyToManyField(Upgrade)

    kategorie = models.CharField(choices=enums.ritual_enum, max_length=2, default=enums.ritual_enum[0][0])

    @staticmethod
    def getShopDisplayFields():
        return super(Ritual_Rune, Ritual_Rune).getShopDisplayFields() + ["kategorie"]


class Rüstung(BaseShop):
    class Meta:
        verbose_name = "Rüstung"
        verbose_name_plural = "Rüstungen"

        ordering = ['name']

    schutz = models.CharField(default="0", max_length=64, blank=True)
    haltbarkeit = models.PositiveIntegerField(default=0)
    damage_speciality = models.TextField(default='', verbose_name="Besonderheiten bei Schadensarten", blank=True)

    slots = models.ManyToManyField(SlotRüstung)
    possible_upgrades = models.ManyToManyField(Upgrade)

    kategorie = models.CharField(choices=enums.ruestung_enum, max_length=2, default=enums.ruestung_enum[0][0])

    @staticmethod
    def getShopDisplayFields():
        return super(Rüstung, Rüstung).getShopDisplayFields() + ["schutz", "haltbarkeit"]


class Technik(BaseShop):
    class Meta:
        verbose_name = "Technik"
        verbose_name_plural = "Technik"

        ordering = ['name']

    kategorie = models.CharField(choices=enums.technik_enum, max_length=2, default=enums.technik_enum[0][0])

    @staticmethod
    def getShopDisplayFields():
        return super(Technik, Technik).getShopDisplayFields() + ["kategorie"]

class Fahrzeug(BaseShop):
    class Meta:
        verbose_name = "Fahrzeug"
        verbose_name_plural = "Fahrzeuge"

        ordering = ['name']

    geschwindigkeit = models.PositiveIntegerField(blank=True, null=True)
    hp = models.PositiveIntegerField(blank=True, null=True)
    erfolge = models.PositiveIntegerField(default=0, blank=True, null=True)

    kategorie = models.CharField(choices=enums.fahrzeuge_enum, max_length=2, default=enums.fahrzeuge_enum[0][0])

    @staticmethod
    def getShopDisplayFields():
        return super(Fahrzeug, Fahrzeug).getShopDisplayFields() + ["geschwindigkeit", "hp", "erfolge", "kategorie"]


class Einbaute(BaseShop):
    class Meta:
        verbose_name = "Einbaute"
        verbose_name_plural = "Einbauten"

        ordering = ['name']

    manifestverlust = models.CharField(max_length=20, null=True, blank=True)

    slots = models.ManyToManyField(SlotEinbaute)
    possible_upgrades = models.ManyToManyField(Upgrade)

    kategorie = models.CharField(choices=enums.einbaute_enum, max_length=2, default=enums.einbaute_enum[0][0])

    @staticmethod
    def getShopDisplayFields():
        return super(Einbaute, Einbaute).getShopDisplayFields() + ["manifestverlust", "kategorie"]


class Zauber(BaseShop):
    class Meta:
        verbose_name = "Zauber"
        verbose_name_plural = "Zauber"

        ordering = ['name']

    astralschaden = models.CharField(max_length=100, default='', null=True, blank=True)
    manaverbrauch = models.CharField(max_length=100, default='', null=True, blank=True)
    verteidigung = models.CharField(max_length=1, choices=enums.zauberverteidigung_enum, default=enums.zauberverteidigung_enum[0][0], verbose_name="Reaktion")

    schaden = models.CharField(max_length=64, default=0)
    schadensart = models.CharField(max_length=1, choices=enums.schadensart_enum, null=True, blank=True)
    wirkbereich = models.TextField(default='', blank=True)
    wirkdauer = models.TextField(default='', blank=True)

    slots = models.ManyToManyField(SlotZauber)
    possible_upgrades = models.ManyToManyField(Upgrade)

    kategorie = models.CharField(choices=enums.zauber_enum, max_length=2, null=True, blank=True)

    @staticmethod
    def getShopDisplayFields():
        return super(Zauber, Zauber).getShopDisplayFields() + ["astralschaden", "manaverbrauch", "verteidigung", "schadensart", "kategorie"]


class Alchemie(BaseShop):
    class Meta:
        verbose_name = "Alchemie"
        verbose_name_plural = "Alchemie"

        ordering = ['name']

    kategorie = models.CharField(choices=enums.alchemie_enum, max_length=2, default=enums.alchemie_enum[0][0])

    @staticmethod
    def getShopDisplayFields():
        return super(Alchemie, Alchemie).getShopDisplayFields() + ["kategorie"]


class Tinker(BaseShop):
    class Meta:
        verbose_name = "für Selbstständige"
        verbose_name_plural = "für Selbstständige"

        ordering = ['name']

    werte = models.TextField(max_length=1500, default='', blank=True)
    kategorie = models.CharField(choices=enums.tinker_enum, max_length=2, default=enums.tinker_enum[0][0])

    minecraft_mod_id = models.CharField(max_length=512, null=True, blank=True)
    wooble_buy_price = models.FloatField(default=1.0)
    wooble_sell_price = models.FloatField(default=1.0)

    @staticmethod
    def getShopDisplayFields():
        return super(Tinker, Tinker).getShopDisplayFields() + ["werte", "kategorie"]

    @staticmethod
    def getIdOdMod():
        return "sc"

    def getMinecraftModId(self):
        return self.minecraft_mod_id if ":" in self.minecraft_mod_id else Tinker.getIdOdMod() + ":" + self.minecraft_mod_id

    def toDict(self):
        return {"id": self.id, "name": self.name, "icon_url": self.getIconUrl()}


class Begleiter(BaseShop):
    class Meta:
        verbose_name = "Begleiter"
        verbose_name_plural = "Begleiter"

        ordering = ['name']

    hp = models.CharField(max_length=64, default='', blank=True)
    physische_reaktion = models.CharField(max_length=64, default='', blank=True)
    astrale_reaktion = models.CharField(max_length=64, default='', blank=True)
    astraler_widerstand = models.CharField(max_length=64, default='', blank=True)
    physischer_widerstand = models.CharField(max_length=64, default='', blank=True)

    slots = models.ManyToManyField(SlotBegleiter)
    possible_upgrades = models.ManyToManyField(Upgrade)


class Engelsroboter(BaseShop):
    class Meta:
        verbose_name = "Engelsroboter"
        verbose_name_plural = "Engelsroboter"

        ordering = ['name']

    ST = models.PositiveSmallIntegerField(default=0, null=False, blank=False, help_text="Stärke")
    UM = models.PositiveSmallIntegerField(default=0, null=False, blank=False, help_text="Umgang")
    MA = models.PositiveSmallIntegerField(default=0, null=False, blank=False, help_text="Magie")
    IN = models.PositiveSmallIntegerField(default=0, null=False, blank=False, help_text="Intelligenz")

    hp = models.CharField(max_length=64, default='')
    physische_reaktion = models.CharField(max_length=64, default='')
    astrale_reaktion = models.CharField(max_length=64, default='')
    astraler_widerstand = models.CharField(max_length=64, default='')
    physischer_widerstand = models.CharField(max_length=64, default='')

    @staticmethod
    def getShopDisplayFields():
        return super(Engelsroboter, Engelsroboter).getShopDisplayFields() + ["ST", "UM", "MA", "IN"]
