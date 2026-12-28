"""The client's own food list, checked against her document.

Each test names the paragraph it pins. The point is not coverage for its own
sake: these are the numbers and exclusions that a language model would
otherwise be trusted to remember, and the prototype has already been bitten
once by a scoring table that drifted from the source while looking fine.

Source: `veye copy/veye copy/VeyeDocuments/AI Chatbot Training.docx` (250804)
and the four `* Food Choices*.xlsx` checklists beside it.
"""

from __future__ import annotations

from app.food_choices import catalog
from app.food_choices.catalog import (
    CARB_UNFAVORABLE_GRAIN,
    CARBOHYDRATE,
    PROTEIN,
)


def test_every_food_carries_the_source_it_came_from():
    """A figure nobody can trace is a figure nobody can check."""
    untraceable = [i.name for i in catalog.ALL_ITEMS if not i.ref]
    assert untraceable == []


def test_no_food_is_listed_twice():
    names = [i.name.casefold() for i in catalog.ALL_ITEMS]
    assert len(names) == len(set(names)), "a duplicate name would make the lookup ambiguous"


def test_the_protein_list_matches_the_members_checklist():
    """`Protein Food Choices.xlsx` has 39 rows: one instruction, three tier
    headings, one write-in row, and 34 foods."""
    assert len(catalog.PROTEINS) == 34
    assert len(catalog.items(PROTEIN, catalog.PROTEIN_BEST)) == 11
    assert len(catalog.items(PROTEIN, catalog.PROTEIN_FAIR)) == 15
    assert len(catalog.items(PROTEIN, catalog.PROTEIN_POOR)) == 8


def test_protein_powder_is_grams_which_is_what_settles_p0249():
    """p0504 carries the same numbers p0249 calls ounces, in grams - which is
    why p0249's aggregate figure is not implemented at all."""
    powder = catalog.find("Protein Powder")
    assert (powder.portion_woman, powder.portion_man) == ("30 grams", "40 grams")
    assert "grams" in catalog.PROTEIN_PORTION_NOTE
    assert "p0504" in catalog.PROTEIN_PORTION_NOTE


def test_no_whole_grain_or_quinoa_is_favourable(): # p0241, p0257, p0334
    quinoa = catalog.find("Quinoa")
    assert quinoa.tier == CARB_UNFAVORABLE_GRAIN
    assert quinoa.favorable is False
    for item in catalog.items(CARBOHYDRATE, CARB_UNFAVORABLE_GRAIN):
        assert item.favorable is False


def test_the_only_favourable_grains_are_barley_and_slow_cooked_oatmeal(): # p0407
    grains = catalog.items(CARBOHYDRATE, catalog.CARB_FAVORABLE_GRAIN)
    assert sorted(i.name for i in grains) == ["Barley", "Slow cooked oatmeal"]
    assert catalog.find("Barley").portion("woman") == "1/2 cup per meal"
    assert catalog.find("Slow cooked oatmeal").portion("man") == "1 cup per meal"


def test_favourable_and_unfavourable_is_a_carbohydrate_distinction(): # p0330
    assert catalog.find("Fish").favorable is None
    assert catalog.find("Butter").favorable is None
    assert catalog.find("Broccoli").favorable is True
    assert catalog.find("Corn").favorable is False


def test_omega_3_fish_oil_is_not_a_meal_fat(): # p0539
    assert "not one of the fats added to a meal" in catalog.OMEGA3_NOT_A_MEAL_FAT_NOTE
    assert catalog.find("Fish oil") is None, "fish oil is not on the fats-to-add list"


def test_portions_differ_by_sex_where_the_source_says_so():
    for name in ("Apple", "Blueberries", "Egg whites", "Cottage cheese"):
        item = catalog.find(name)
        assert item.portion_woman != item.portion_man, name


