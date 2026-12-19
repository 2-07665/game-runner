"""Which keys of ok-ww's ``configs/*.json`` each task sets from the Sheet."""

from __future__ import annotations

from ...core.overlay import Changes, ConfigOverlay  # noqa: F401  (ConfigOverlay is used through this module)
from .sheet import SheetConfig
from .stamina import farm_index

DAILY_FARMS = ("Tacet Suppression", "Forgery Challenge", "Simulation Challenge")
MATERIALS = {"共鸣者经验": "Resonator EXP", "武器经验": "Weapon EXP", "贝币": "Shell Credit"}
STAMINA_TASKS = ("TacetTask", "ForgeryTask", "SimulationTask")

def stamina_task(config: SheetConfig) -> str:
    return STAMINA_TASKS[farm_index(config.which_to_farm)]


def changes_for(mode: str, config: SheetConfig) -> Changes:
    """The keys each mode sets, taken from the Sheet."""
    material = MATERIALS.get(config.simulation_material.strip(), "Shell Credit")
    if mode == "weekly":
        return {}
    if mode == "stamina":
        task = stamina_task(config)
        keys = {
            "TacetTask": {"Which Tacet Suppression to Farm": config.tacet_serial},
            "ForgeryTask": {"Which Forgery Challenge to Farm": config.forgery_serial},
            "SimulationTask": {"Material Selection": material},
        }[task]
        return {f"{task}.json": keys}
    targets = []
    if config.farm_nightmare_purification:
        targets.append("Nightmare Purification")
    if config.farm_tacet_discord_nest:
        targets.append("Tacet Discord Nest")
    full_nightmare = config.run_nightmare and bool(targets)
    return {
        "DailyTask.json": {
            "Which to Farm": DAILY_FARMS[farm_index(config.which_to_farm)],
            "Which Tacet Suppression to Farm": config.tacet_serial,
            "Which Forgery Challenge to Farm": config.forgery_serial,
            "Material Selection": material,
            "Farm Nightmare Nest for Daily Echo": bool(targets),
            "Additional Tasks to Run After Daily Task": ["Auto Farm all Nightmare Nest"] if full_nightmare else [],
        },
        "NightmareNestTask.json": {"Which to Farm": targets},
    }
