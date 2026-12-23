"""「任选一种材料」的配方：小范围的候选逐一展开，大标签取代表。"""

from __future__ import annotations

from bingo_grading.recipes.facts import Conversion
from bingo_grading.sources.actions.build import _ingredient_variants
from bingo_grading.sources.actions.common import MAX_INGREDIENT_CHOICES


def _conversion(*slots: tuple[tuple[str, ...], float]) -> Conversion:
    counts: dict[str, float] = {}
    for choices, qty in slots:
        counts[choices[0]] = counts.get(choices[0], 0.0) + qty
    return Conversion(
        output="torch",
        yields=4.0,
        inputs=tuple(sorted(counts.items())),
        serializer="minecraft:crafting_shaped",
        source_file="torch.json",
        candidates=tuple(choices for choices, _ in slots),
        slot_qty=tuple(qty for _, qty in slots),
    )


def test_small_choice_is_expanded() -> None:
    found = [dict(v.inputs) for v in _ingredient_variants(_conversion((("coal", "charcoal"), 1.0), (("stick",), 1.0)))]
    assert found == [{"coal": 1.0, "stick": 1.0}, {"charcoal": 1.0, "stick": 1.0}]


def test_slots_with_the_same_choices_switch_together() -> None:
    pair = ("red", "brown")
    found = [dict(v.inputs) for v in _ingredient_variants(_conversion((pair, 1.0), (pair, 1.0)))]
    assert found == [{"red": 2.0}, {"brown": 2.0}]


def test_large_tag_keeps_its_representative() -> None:
    planks = tuple(f"planks_{n}" for n in range(MAX_INGREDIENT_CHOICES + 1))
    assert len(_ingredient_variants(_conversion((planks, 8.0)))) == 1
