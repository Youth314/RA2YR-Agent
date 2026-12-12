"""Declarative P0 event metadata and EVA perception mapping.

The runtime treats events as generic envelopes.  This catalog only adds
documentation fields and *perception* hints; it never turns an EVA key into a
game fact, and it never infers that a voice was actually audible.
"""

from __future__ import annotations

from typing import Any, Mapping

#: P0 event fields.  Extra fields are allowed; unknown events pass through.
EVENT_FIELDS: dict[str, tuple[str, ...]] = {
    "unit_lost": ("house_id", "type_id", "type_name", "kind", "cell_x", "cell_y"),
    "building_under_attack": ("house_id", "type_id", "type_name", "cell_x", "cell_y"),
    "harvester_under_attack": ("house_id", "type_id", "type_name", "kind", "cell_x", "cell_y"),
    "player_defeated": ("house_id", "is_local"),
    "building_ready_to_place": ("type_id", "type_name", "line", "house_id"),
    "low_power": ("house_id", "power_output", "power_drain", "low_power"),
    "superweapon_ready": ("house_id", "type", "id"),
    "superweapon_launched": ("house_id", "type", "id"),
    "match_ended": ("match_id", "stage", "result"),
    "unit_delivered": ("type_id", "type_name", "line", "house_id", "cell_x", "cell_y"),
    "match_outcome": ("house_id", "result", "campaign"),
    "funds_low": ("house_id", "money", "factory_count"),
    "building_captured": ("old_house_id", "new_house_id", "type_id", "cell_x", "cell_y", "role", "tech_building", "capture_eva"),
    "building_infiltrated": ("owner_house_id", "infiltrator_house_id", "type_id", "cell_x", "cell_y", "role", "effect"),
    "superweapon_detected": ("owner_house_id", "type_id", "cell_x", "cell_y", "sw_type", "sw_id", "list_index"),
    "building_sold": ("type_id", "cell_x", "cell_y"),
    "unit_promoted": ("type_id", "cell_x", "cell_y", "rank"),
    "production_started": ("line", "type_id", "type_name", "resumed"),
    "production_held": ("line", "type_id", "type_name"),
    "production_canceled": ("line", "type_id", "type_name", "all"),
    "production_refused": ("line", "type_id", "reason"),
}

_READY = {
    0: "EVA_NuclearMissileReady",
    1: "EVA_IronCurtainReady",
    2: "EVA_LightningStormReady",
    3: "EVA_ChronosphereReady",
    5: "EVA_ReinforcementsReady",
    6: "EVA_ReinforcementsReady",
    7: "EVA_PsychicDominatorReady",
    8: "EVA_SpyPlaneReady",
    9: "EVA_GeneticMutatorReady",
    10: "EVA_ForceShieldReady",
    11: "EVA_PsychicRevealReady",
}

_LAUNCHED = {
    0: "EVA_NuclearMissileLaunched",
    1: "EVA_IronCurtainActivated",
    2: "EVA_LightningStormCreated",
    4: "EVA_ChronosphereActivated",
    7: "EVA_PsychicDominatorActivated",
    9: "EVA_GeneticMutatorActivated",
}

_DETECTED = {
    0: "EVA_NuclearSiloDetected",
    1: "EVA_IronCurtainDetected",
    2: "EVA_WeatherDeviceReady",
    3: "EVA_ChronosphereDetected",
    7: "EVA_PsychicDominatorDetected",
    9: "EVA_GeneticMutatorDetected",
}


def _int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return None


def _perception(key: str, **values: Any) -> dict[str, Any]:
    return {"key": key, **{name: value for name, value in values.items()
                           if value is not None}}


def event_perception(event: str, data: Mapping[str, Any]) -> tuple[dict[str, Any], ...]:
    """Return EVA hints for a fact event.  Empty means no EVA mapping."""
    if event == "unit_lost":
        return (_perception("EVA_UnitLost"),)
    if event == "building_under_attack":
        return (_perception("EVA_OurBaseIsUnderAttack"),)
    if event == "harvester_under_attack":
        return (_perception("EVA_OreMinerUnderAttack"),)
    if event == "player_defeated":
        return (_perception("EVA_YouHaveLost" if data.get("is_local") is True
                            else "EVA_PlayerDefeated"),)
    if event == "building_ready_to_place":
        return (_perception("EVA_ConstructionComplete"),)
    if event == "low_power":
        if data.get("has_construction_yard", True):
            return (_perception("EVA_LowPower"),)
        return ()
    if event == "superweapon_ready":
        key = _READY.get(_int(data.get("type")))
        return (_perception(key),) if key else ()
    if event == "superweapon_launched":
        key = _LAUNCHED.get(_int(data.get("type")))
        return (_perception(key),) if key else ()
    if event == "unit_delivered":
        return (_perception("EVA_UnitReady"),)
    if event == "match_outcome":
        result = data.get("result")
        if data.get("campaign") is True:
            return (_perception("EVA_MissionAccomplished" if result == "won"
                                else "EVA_MissionFailed"),)
        if result == "won":
            return (_perception("EVA_YouAreVictorious"),)
        # Non-campaign local loss already has a canonical EVA mapping on
        # player_defeated; do not emit the same EVA again from match_outcome.
        return ()
    if event == "funds_low":
        return (_perception("EVA_InsufficientFunds"),)
    if event == "building_sold":
        return (_perception("EVA_StructureSold"),)
    if event == "unit_promoted":
        return (_perception("EVA_UnitPromoted"),)
    if event == "production_started":
        return (_perception("EVA_Training" if data.get("line") == "infantry"
                            else "EVA_Building"),)
    if event == "production_held":
        return (_perception("EVA_OnHold"),)
    if event == "production_canceled":
        return (_perception("EVA_Canceled"),)
    if event == "production_refused":
        return (_perception("EVA_UnableToComply"),)
    if event == "building_captured":
        tech = data.get("tech_building") is True
        role = data.get("role")
        capture_eva = data.get("capture_eva")
        if tech and role == "old_owner":
            return (_perception("EVA_TechBuildingLost"),)
        if tech and role == "new_owner":
            return (_perception("EVA_TechBuildingCaptured"),)
        if capture_eva:
            return (_perception(str(capture_eva)),)
        return (_perception("EVA_BuildingCaptured"),)
    if event == "building_infiltrated":
        effect = data.get("effect")
        role = data.get("role")
        by_effect = {
            "radar": ("EVA_RadarSabotaged", "EVA_BuildingInfRadarSabotaged"),
            "power": ("EVA_PowerSabotaged", "EVA_EnemyBasePoweredDown"),
            "cash": ("EVA_CashStolen", "EVA_BuildingInfCashStolen"),
            "tech": ("EVA_TechnologyStolen", "EVA_NewTechnologyAcquired"),
        }
        if effect in by_effect:
            key = by_effect[effect][0 if role == "owner" else 1]
            return (_perception(key),)
        return (_perception("EVA_BuildingInfiltrated"),)
    if event == "superweapon_detected":
        key = _DETECTED.get(_int(data.get("sw_type")))
        return (_perception(key),) if key else ()
    if event == "match_ended":
        return (_perception("EVA_BattleControlTerminated"),)
    return ()
