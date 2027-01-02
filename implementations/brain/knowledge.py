"""Textbook formula packs that produce a re-runnable calculation notebook.

A "physics workflow" or an "electronics workflow" is, concretely, a set of
standard formulas with the units they expect. This module keeps those formulas
as data: each one names its inputs, gives an expression the unit engine can
fold, and states the assumptions under which it holds. Filling a pack with
values produces a notebook, so the arithmetic is checked for dimension and can
be re-run later - the pack itself never computes anything on its own.

Only formulas that survive `science.evaluate` are listed: the engine has no
trigonometric or power functions and no parentheses in unit expressions, so a
rotational model has nowhere to live. Compound units work as a product chain
(`J/kg/K`, `W/m/K`, `kg/m^3`), which is what the thermal adapter relies on; a
formula needing `v^2` or `sin(θ)` is absent rather than faked.
A pack is a formula library, not domain expertise, and its validity notes say
where each formula stops being true.
"""
from __future__ import annotations

import re
from typing import Any, Mapping, Sequence

from .notebook import Notebook, NotebookError
from .science import UnitError, parse_quantity
from .store import BrainStore

_REFERENCE = re.compile(r"\{\{\s*([A-Za-z0-9_]{1,40})\s*\}\}")


class KnowledgeError(ValueError):
    """A pack, a formula or a set of inputs that cannot be used as stated."""


def _formula(key: str, title: str, expression: str, inputs: Sequence[str],
             assumptions: Sequence[str], validity: str) -> dict[str, Any]:
    return {"key": key, "title": title, "expression": expression,
            "inputs": list(inputs), "assumptions": list(assumptions),
            "validity": validity}


PACKS: dict[str, dict[str, Any]] = {
    "mechanics": {
        "title": "Механика и термодинамика",
        "description": "Силы, работа, мощность, давление, скорость и теплота "
                       "при постоянной мощности.",
        "limits": ("нет тригонометрических и степенных функций, поэтому "
                   "наклонные плоскости и теплоёмкость J/(kg*K) не "
                   "поддерживаются"),
        "inputs": {"mass": "kg", "gravity": "m/s^2", "acceleration": "m/s^2",
                   "distance": "m", "time": "s", "area": "m^2"},
        "formulas": [
            _formula("weight", "Вес тела", "{{mass}} * {{gravity}}",
                     ("mass", "gravity"),
                     ("ускорение свободного падения постоянно",),
                     "вблизи поверхности Земли; на орбите формула неверна"),
            _formula("force", "Второй закон Ньютона", "{{mass}} * {{acceleration}}",
                     ("mass", "acceleration"),
                     ("масса постоянна", "движение в инерциальной системе"),
                     "только при постоянной массе и скорости много меньше c"),
            _formula("work", "Работа постоянной силы", "{{force}} * {{distance}}",
                     ("force", "distance"),
                     ("сила направлена вдоль перемещения",),
                     "при угле между силой и перемещением нужен cos, которого "
                     "в движке нет"),
            _formula("power", "Мощность", "{{work}} / {{time}}",
                     ("work", "time"),
                     ("работа распределена равномерно",),
                     "средняя мощность; мгновенная требует производной"),
            _formula("pressure", "Давление", "{{force}} / {{area}}",
                     ("force", "area"),
                     ("сила перпендикулярна площади",),
                     "для жидкости нужно гидростатическое давление ρgh"),
            _formula("speed", "Средняя скорость", "{{distance}} / {{time}}",
                     ("distance", "time"),
                     ("движение без остановок не моделируется",),
                     "средняя, не мгновенная скорость"),
            _formula("heat", "Теплота при постоянной мощности",
                     "{{power}} * {{time}}", ("power", "time"),
                     ("вся мощность идёт в нагрев", "нет потерь в среду"),
                     "идеализация; реальные потери и теплоёмкость не учтены"),
        ],
    },
    "materials": {
        "title": "Материалы и прочность",
        "description": "Плотность, напряжение, деформация и запас прочности.",
        "limits": ("нет таблицы свойств материалов: прочность и плотность "
                   "нужно вводить из паспорта материала"),
        "inputs": {"mass": "kg", "volume": "m^3", "force": "N", "area": "m^2",
                   "elongation": "m", "length": "m", "strength": "Pa"},
        "formulas": [
            _formula("density", "Плотность", "{{mass}} / {{volume}}",
                     ("mass", "volume"),
                     ("материал однороден",),
                     "для композитов и пустот даёт только среднее значение"),
            _formula("stress", "Напряжение", "{{force}} / {{area}}",
                     ("force", "area"),
                     ("сечение работает равномерно",),
                     "у концентраторов напряжения реальное значение выше"),
            _formula("strain", "Относительная деформация",
                     "{{elongation}} / {{length}}", ("elongation", "length"),
                     ("деформация упругая и малая",),
                     "после предела текучести формула неприменима"),
            _formula("safety_factor", "Запас прочности",
                     "{{strength}} / {{stress}}", ("strength", "stress"),
                     ("прочность взята из паспорта, а не измерена",),
                     "запас больше 1 не гарантирует безопасность: нужны "
                     "испытания, усталость и допуски"),
        ],
    },
    "electronics": {
        "title": "Электроника и управление",
        "description": "Закон Ома, мощность, заряд и энергия в цепи "
                       "постоянного тока.",
        "limits": ("только цепи постоянного тока; переходные процессы, "
                   "индуктивность и ёмкость не моделируются"),
        "inputs": {"voltage": "V", "current": "A", "time": "s"},
        "formulas": [
            _formula("power", "Мощность в цепи", "{{voltage}} * {{current}}",
                     ("voltage", "current"),
                     ("нагрузка чисто активная",),
                     "для реактивной нагрузки нужен cos φ"),
            _formula("resistance", "Сопротивление по закону Ома",
                     "{{voltage}} / {{current}}", ("voltage", "current"),
                     ("сопротивление постоянно", "температура не меняется"),
                     "нагрев проводника меняет сопротивление"),
            _formula("charge", "Перенесённый заряд", "{{current}} * {{time}}",
                     ("current", "time"), ("ток постоянен",),
                     "при переменном токе нужен интеграл"),
            _formula("energy", "Энергия за время",
                     "{{voltage}} * {{current}} * {{time}}",
                     ("voltage", "current", "time"),
                     ("напряжение и ток постоянны",),
                     "не учитывает КПД преобразователя"),
        ],
    },
    "robotics": {
        "title": "Робототехника",
        "description": "Момент, путь колеса, время работы от батареи и "
                       "редуктор.",
        "limits": ("нет кинематики манипулятора: обратная задача требует "
                   "тригонометрии, которой в движке нет"),
        "inputs": {"force": "N", "radius": "m", "circumference": "m",
                   "revolutions": "1", "charge": "A*s", "current": "A",
                   "ratio": "1"},
        "formulas": [
            _formula("torque", "Момент на плече", "{{force}} * {{radius}}",
                     ("force", "radius"),
                     ("сила перпендикулярна плечу",),
                     "динамические нагрузки и удары не учтены"),
            _formula("travel", "Путь колеса",
                     "{{circumference}} * {{revolutions}}",
                     ("circumference", "revolutions"),
                     ("нет проскальзывания",),
                     "на реальной поверхности путь меньше из-за пробуксовки"),
            _formula("runtime", "Время работы от заряда",
                     "{{charge}} / {{current}}", ("charge", "current"),
                     ("ток разряда постоянен", "ёмкость не зависит от тока"),
                     "реальная ёмкость падает при большом токе и на холоде"),
            _formula("gear", "Момент на выходе редуктора",
                     "{{torque}} * {{ratio}}", ("torque", "ratio"),
                     ("потери в редукторе не учтены",),
                     "КПД редуктора снижает реальный момент"),
        ],
    },
}


def steps_for(pack_name: str, values: Mapping[str, Any]) -> dict[str, Any]:
    """Validate values against a pack and return its steps, without a store.

    Shared by the notebook path and the simulation adapter so that a solver run
    and a saved notebook can never disagree about what a pack means.
    """
    pack = PACKS.get(str(pack_name))
    if pack is None:
        raise KnowledgeError(f"unknown pack {pack_name!r}; known packs: "
                             + ", ".join(sorted(PACKS)))
    derived = {formula["key"] for formula in pack["formulas"]}
    needed: list[str] = []
    for formula in pack["formulas"]:
        for key in _REFERENCE.findall(formula["expression"]):
            if key not in needed and key not in derived:
                needed.append(key)
    provided = {str(key): str(value).strip() for key, value in values.items()}
    missing = [key for key in needed if not provided.get(key)]
    if missing:
        raise KnowledgeError(
            f"pack {pack_name} needs {', '.join(missing)}; "
            f"required inputs are {', '.join(needed)}")
    computed = sorted(set(provided) & derived)
    if computed:
        raise KnowledgeError(
            f"pack {pack_name} computes {', '.join(computed)} itself; pass its "
            "inputs instead of the result")
    unused = sorted(set(provided) - set(needed))
    if unused:
        raise KnowledgeError(
            f"pack {pack_name} does not use {', '.join(unused)}; an ignored "
            "value would be a wrong answer")
    expected = pack.get("inputs", {})
    for key, value in provided.items():
        if not value or key not in expected:
            continue
        try:
            given = parse_quantity(value).canonical()
            wanted = parse_quantity(f"1 {expected[key]}").canonical()
        except UnitError as exc:
            raise KnowledgeError(f"{key}: {exc}") from exc
        if given.unit.dimension != wanted.unit.dimension:
            raise KnowledgeError(
                f"{key} must be a {expected[key]} quantity, got"
                f" {given.unit.symbol}")
    steps = [{"name": key, "expression": provided[key], "note": "вход"}
             for key in needed]
    steps += [{"name": formula["key"], "expression": formula["expression"],
               "note": formula["title"]} for formula in pack["formulas"]]
    return {"pack": pack_name, "pack_spec": pack, "steps": steps,
            "required": needed, "values": provided,
            "formula_keys": [formula["key"] for formula in pack["formulas"]]}


class Knowledge:
    """List formula packs and turn one into a checked notebook."""

    def __init__(self, store: BrainStore, notebook: Notebook) -> None:
        self.store = store
        self.notebook = notebook

    def packs(self) -> list[dict[str, Any]]:
        return [{"name": name, "title": pack["title"],
                 "description": pack["description"],
                 "formulas": len(pack["formulas"]), "limits": pack["limits"]}
                for name, pack in PACKS.items()]

    def pack(self, name: str) -> dict[str, Any]:
        pack = PACKS.get(str(name))
        if pack is None:
            raise KnowledgeError(f"unknown pack {name!r}; known packs: "
                                 + ", ".join(sorted(PACKS)))
        return {"name": name, **pack}

    def required_inputs(self, name: str) -> list[str]:
        """Names the caller must supply: referenced by a formula, not computed by one."""
        pack = self.pack(name)
        derived = {formula["key"] for formula in pack["formulas"]}
        found: list[str] = []
        for formula in pack["formulas"]:
            for key in _REFERENCE.findall(formula["expression"]):
                if key not in found and key not in derived:
                    found.append(key)
        return found

    def computed(self, name: str) -> list[str]:
        return [formula["key"] for formula in self.pack(name)["formulas"]]

    def steps(self, name: str, values: Mapping[str, Any]) -> list[dict[str, str]]:
        """Fill every formula from the given values, refusing what is missing."""
        return steps_for(name, values)["steps"]

    def create_notebook(self, project_id: str, name: str, values: Mapping[str, Any],
                        title: str = "", notebook_id: str | None = None
                        ) -> dict[str, Any]:
        """Build a notebook from the pack, with the caller's values as inputs."""
        self.store.get_project(project_id)
        pack = self.pack(name)
        prepared = steps_for(name, values)
        steps = prepared["steps"]
        provided = prepared["values"]
        identifier = notebook_id or f"{name}-расчёт"
        document_title = (title or f"{pack['title']}: расчёт").strip()
        try:
            saved = self.notebook.create(project_id, document_title, steps,
                                         identifier)
        except NotebookError as exc:
            raise KnowledgeError(f"pack {name}: {exc}") from exc
        self.store.log_event(project_id, "knowledge_pack_used", {
            "pack": name, "notebook_id": saved["notebook_id"],
            "formulas": len(steps), "inputs": list(provided)})
        return {**saved, "pack": name, "formula_keys": prepared["formula_keys"],
                "pack_limits": pack["limits"]}
