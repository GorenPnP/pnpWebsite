from .models.relshop import RelRamsch, RelShop
from .permissions import CustomPermission


def validate_RelModel(request, Model: type[RelShop], pk: int):

    # get rel
    qs = Model.objects.select_related("char__eigentümer", "char__card", "item__firma").filter(pk=pk)
    if Model != RelRamsch: qs = qs.prefetch_related("item")
    rel_shop = qs.first()

    # assert item existance
    if not rel_shop:
        return {"error": "Item konnte nicht im Inventar gefunden werden.", "rel": None}

    # assert user requesting to use an item
    if not request.user.has_perm(CustomPermission.SPIELLEITUNG.value) and rel_shop.char.eigentümer != request.spieler:
        return {"error": "Es ist nicht dein Charakter, von dem du Items benutzen willst.", "rel": None}

    return {"error": None, "rel": rel_shop}