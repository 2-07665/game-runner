"""Run a circuit of overworld challenges, confirming each kill on the map."""

import csv
import math
import unicodedata
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import datetime

from ok import TaskDisabledException

from src.combat import Combat
from src.core.base_mixin.map_mixin import (
    MARKER_LIST,
    PANEL_ACTIONS,
    PANEL_TITLE,
    WORLD_BUTTON,
    MapLockedError,
    MapUnavailableError,
    WaypointLockedError,
    _label,
    _named_box,
)
from src.core.user_data import REPORTS_DIR
from src.data.game_map import map_catalog
from .world_boss import BossTarget, boss_targets
from src.icons import Icons
from src.image.combat_hud import on_foot_attack_visible, read_boss_state
from src.image.kibo_hunt import ShinyConfirmation, has_kibo_target_lock
from src.image.map_location import locate_map_view
from src.image.route_navigation import MinimapLocator
from src.route.navigation import FlightControl, RouteKeys, RouteNavigationError
from src.route.store import RoutePose
from src.route.task import BaseRouteTask

LEVEL_NUMERALS = ("I", "II", "III", "IV", "V", "VI", "VII")
LOCKED_PREVIEW = object()
DIFFICULTIES = {
    100000: ("新芽山谷地图等级", 1),
    101000: ("弗利斯城邦地图等级", 2),
}

# Closed circuits planned on the atlas. A vertical pan covers roughly half
# the distance of a horizontal pan. Keep the two halves of each region local.
CIRCUITS = (
    (1001005, 1001014, 1001004, 1001001, 1001019, 1001018, 1001015),
    (1001011, 1001002, 1001017, 1001016, 1001012, 1001013, 1001003, 1001010),
    (1011004, 1011006, 1011010, 1011012, 1011005),
    (1011007, 1011009, 1011001, 1011008, 1011011),
)


@dataclass(frozen=True)
class Challenge:
    remaining: int | None  # Undiscovered marker has no counter.
    cooldown: int = 0


class BossReport:
    """Append one closed CSV row per visit, including cancelled and failed visits."""

    phases = ("wait", "map", "select", "travel", "approach", "local_check", "combat", "verify", "return_hud")

    def __init__(self, task, limit):
        self.task = task
        self.limit = limit
        self.path = REPORTS_DIR / "world_boss" / f"{datetime.now():%Y%m%d-%H%M%S-%f}-partial.csv"
        self.previous = None

    def phase(self, name):
        now = self.task.active_time()
        self.seconds[self.current] += now - self.since
        self.since = now
        self.current = name

    @contextmanager
    def visit(self, target, group, rematch):
        self.current = "wait"
        self.seconds = dict.fromkeys(self.phases, 0.0)
        self.since = self.task.active_time()
        self.before = self.after = None
        self.row = {
            "started": datetime.now().astimezone().isoformat(timespec="milliseconds"),
            "limit": self.limit,
            "circuit": group + 1,
            "previous_id": self.previous,
            "boss_id": target.marker.id,
            "boss": target.marker.name,
            "departure_id": target.departure.id,
            "rematch": int(rematch),
            "travel_attempts": 0,
            "map_retries": 0,
            "offset_m": None,
            "corrected_m": None,
            "special": "",
            "result": "interrupted",
            "error": "",
        }
        try:
            yield
        except SpecialNearby as exc:
            self.row.update(result="special_skip", special=str(exc))
            raise
        except Exception as exc:
            self.row["result"] = "cancelled" if isinstance(exc, TaskDisabledException) else "failed"
            self.row["error"] = type(exc).__name__
            raise
        finally:
            self.phase(self.current)
            self.row["last_phase"] = self.current
            for key, state in (("before", self.before), ("after", self.after)):
                self.row[key] = state.remaining if state else None
                self.row[f"{key}_cd_s"] = state.cooldown if state else None
            self.row.update({f"{p}_s": round(v, 3) for p, v in self.seconds.items()})
            self.row["total_s"] = round(sum(self.seconds.values()), 3)
            if self.row["travel_attempts"]:
                self.previous = target.marker.id if self.after else None
            self._append()

    def _append(self):
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8-sig", newline="") as output:
                writer = csv.DictWriter(output, fieldnames=self.row)
                if not output.tell():
                    writer.writeheader()
                writer.writerow(self.row)
        except (OSError, csv.Error) as exc:
            self.task.logger.warning(f"Boss timing report {self.path}: {exc}")
            self.path = None

    def complete(self):
        if self.path:
            try:
                if not self.path.exists():
                    return
                self.path = self.path.rename(self.path.with_name(self.path.name.replace("-partial", "-complete")))
                self.task.log_info(f"Boss timing report {self.path}")
            except OSError as exc:
                self.task.logger.warning(f"Boss timing report {self.path}: {exc}")


class SpecialNearby(Exception):
    """A confirmed badge may belong to the boss or a nearby Kibo."""


class BossEncountered(Exception):
    """Stop walking and release route keys before combat takes control."""


class TakeoffError(RouteNavigationError):
    """The initial climb could not be measured at the departure point."""


class WorldBossTask(BaseRouteTask):
    start_ensure_main_timeout = 180  # ok-ap allows 90 s for the login, too short when the game loads slowly

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "地图首领讨伐"
        self.description = self.tr("轮流挑战地图首领，跳过已达每日上限的目标。请预先选择飞行坐骑。")
        self.icon = Icons.Task
        self.default_config = {"每个首领最多击败次数": 5}
        self.config_type = {"每个首领最多击败次数": {"min": 1, "max": 5, "step": 1}}
        for key, minimum in DIFFICULTIES.values():
            self.default_config[key] = 2
            self.config_type[key] = {"min": minimum, "max": len(LEVEL_NUMERALS), "step": 1}
        self._approaching = False
        self._special = ShinyConfirmation()

    def _check_special(self, frame):
        if badges := self._special.scan(frame, self.executor.method):
            raise SpecialNearby("小地图" if badges[0].minimap else "场景")

    def _inspect_frame(self, frame):
        if frame is None:
            return
        if self._approaching:
            self._check_special(frame)
            if read_boss_state(frame).present and on_foot_attack_visible(frame):
                raise BossEncountered

    def has_target_lock(self, frame):
        return has_kibo_target_lock(frame)

    def _tracking_panel(self, target):
        area, point = target.area, target.marker
        names = self._map_names("waypoint", point)
        unknown = self.lang.world_boss.matchers_for_all_locales("unknown")
        self._reveal_waypoint(area, point)
        next_click = 0
        for frame in self.loop(time_out=9, raise_if_time_out=False):
            if frame is None or self.is_loading_screen(frame):
                continue
            titles = self.ocr(*PANEL_TITLE, frame=frame)
            if self._map_text(frame, "track", PANEL_ACTIONS):
                if _named_box(titles, names):
                    return False
                if any(p.search(box.name) for p in unknown for box in titles):
                    # All undiscovered bosses share the same title. The selected
                    # map marker must actually be centred on these coordinates.
                    view = locate_map_view(frame, area)
                    h, w = frame.shape[:2]
                    if view and math.dist(view.map_to_screen(*point.pixel), (w / 2, h / 2)) < 0.035 * h:
                        return True
                continue
            if self.active_time() < next_click or not self._map_text(frame, "world_title", WORLD_BUTTON):
                continue
            if item := _named_box(self.ocr(*MARKER_LIST, frame=frame), names):
                self.click(item)
            elif view := locate_map_view(frame, area):
                h, w = frame.shape[:2]
                x, y = view.map_to_screen(*point.pixel)
                if not (0.12 * w < x < 0.84 * w and 0.14 * h < y < 0.85 * h):
                    continue
                self.click(round(x), round(y))
            next_click = self.active_time() + 0.65
        raise MapUnavailableError(f"Tracking marker not confirmed: {point.name}")

    def _read_challenge(self, frame, point):
        names = self._map_names("waypoint", point)
        if not _named_box(self.ocr(*PANEL_TITLE, frame=frame), names):
            return None
        lang = self.lang.world_boss
        # Mythical bosses also have a weekly /1 row above the daily /5.
        counts = [
            int(match[1])
            for word in self.ocr(0.91, 0.365, 0.965, 0.59, frame=frame)
            if (match := lang.remaining.fullmatch("".join(word.name.split())))
        ]
        if len(counts) != 1:
            return None
        for word in self.ocr(0.76, 0.095, 0.986, 0.135, frame=frame):
            if match := lang.respawn.search("".join(word.name.split())):
                hours, minutes, seconds = map(int, match.groups("0"))
                return Challenge(counts[0], hours * 3600 + minutes * 60 + seconds)
        return Challenge(counts[0])

    def _inspect_target(self, target):
        try:
            return self._read_panel(target)
        except (MapLockedError, WaypointLockedError):
            raise
        except MapUnavailableError as exc:
            # Re-open a stuck atlas once. Only repeat the read, never a fight.
            if getattr(self, "_report", None) is not None:
                self._report.row["map_retries"] += 1
            self.logger.warning(f"{target.marker.name} map: {exc}")
            self._return_map_hud()
            return self._read_panel(target)

    def _read_panel(self, target):
        self.open_region_map(target.area.id)
        if target.departure == target.marker:
            self._select_waypoint(target.area, target.marker)
        elif self._tracking_panel(target):
            return Challenge(None)
        last = None
        for frame in self.loop(time_out=5, raise_if_time_out=False):
            current = self._read_challenge(frame, target.marker) if frame is not None else None
            if current and last and current.remaining == last.remaining and abs(current.cooldown - last.cooldown) <= 2:
                return current
            last = current
        raise MapUnavailableError(f"Daily counter unreadable: {target.marker.name}")

    def _select_departure(self, target):
        # Keep the map centred on the boss. Closing the entire atlas would
        # reset the view to the player, possibly on another continent.
        next_back = 0
        for frame in self.loop(time_out=6, raise_if_time_out=False):
            if frame is None or self.is_loading_screen(frame):
                continue
            if self._map_text(frame, "world_title", WORLD_BUTTON) and locate_map_view(frame, target.area):
                self._select_waypoint(target.area, target.departure)
                return
            if self.active_time() >= next_back and self._map_text(frame, "track", PANEL_ACTIONS):
                self.send_key("esc", down_time=0.08)
                next_back = self.active_time() + 0.6
        raise MapUnavailableError(f"Lost the regional map for {target.marker.name}")

    def _travel(self, target):
        area, start = target.area, target.departure
        self._report.phase("select")
        if start != target.marker:
            self._select_departure(target)
        self._report.phase("travel")
        self._report.row["travel_attempts"] += 1
        self._arrival_hud(area=area, point=start)
        locator = MinimapLocator(area, start.spawn_xz)
        here = self._resting_position(locator)
        if math.dist(here, start.spawn_xz) > 4:
            raise MapUnavailableError(f"Unexpected spawn: {here}")
        self.log_info(f"{target.marker.name} spawn {here}, target {target.xz}")
        self._report.phase("approach")
        if target.climb:
            self._fly(locator, target)
        self._walk(locator, target.xz)

    def _fly(self, locator, target):
        if not self._set_mounted(True):
            raise RouteNavigationError(self.tr("未能确认骑乘状态。"))
        self._ensure_airborne()
        here = self._resting_position(locator)
        with RouteKeys(self.executor.interaction, self._can_drive) as keys:
            flight = FlightControl()
            start = RoutePose(here, True)
            lift = RoutePose(here, True, lift=1, lift_seconds=target.climb / 8)
            try:
                self._replay_hover(locator, [lift, start], keys, flight)
            except RouteNavigationError as exc:
                if not self._can_drive():
                    raise
                raise TakeoffError(str(exc)) from exc
            self._follow_line(
                locator,
                [start, RoutePose(target.xz, True)],
                keys,
                flight,
                align_departure=True,
                stop_at_end=True,
                coast_seconds=0.55,
                arrival_radius=5,
            )
        here = self._resting_position(locator)
        if math.dist(here, target.xz) > 15:
            raise RouteNavigationError(f"Flight missed {target.marker.name}: {here}")
        if not self._set_mounted(False):
            raise RouteNavigationError(self.tr("未能确认骑乘状态。"))
        self._landed(locator)

    def _walk(self, locator, goal, *, correct=False):
        self._approaching = True
        try:
            here = self._resting_position(locator)
            distance = math.dist(here, goal)
            radius = 1.5 if correct else 4
            if correct:
                self._report.row["offset_m"] = round(distance, 2)
                if distance > 25:
                    raise RouteNavigationError(f"Outside local correction range: {distance:.1f} m")
            if distance > radius:
                with RouteKeys(self.executor.interaction, self._can_drive) as keys:
                    self._follow_line(
                        locator,
                        [RoutePose(here, False), RoutePose(goal, False)],
                        keys,
                        align_departure=True,
                        arrival_radius=radius,
                    )
                if correct:
                    distance = math.dist(self._resting_position(locator), goal)
            if correct:
                self._report.row["corrected_m"] = round(distance, 2)
                self.log_info(f"回位 {self._report.row['offset_m']} m -> {distance:.2f} m")
        except BossEncountered:
            pass
        finally:
            self._approaching = False

    def _fight(self):
        combat = Combat(self, auto_lock_by_default=True)
        deadline = self.active_time() + 180
        combat.combat_end_condition = lambda: self.active_time() >= deadline
        visible_since = None
        for frame in self.loop(time_out=15, raise_if_time_out=False):
            if frame is None or self.is_loading_screen(frame):
                visible_since = None
                continue
            self._check_special(frame)
            if not read_boss_state(frame).present or not on_foot_attack_visible(frame):
                visible_since = None
                continue
            if visible_since is None:
                visible_since = self.active_time()
                continue
            if self.active_time() - visible_since < 0.65:
                continue
            if combat.combat_once(raise_if_not_found=False):
                self.log_info(str(combat.last_result))
                return
        raise RouteNavigationError(self.tr("未能确认首领进入战斗。"))

    def _near_respawn(self, target, ready):
        self._report.phase("local_check")
        locator = MinimapLocator(target.area, target.xz)
        try:
            for frame in self.loop(time_out=3, raise_if_time_out=False):
                if frame is None or self.is_loading_screen(frame) or not on_foot_attack_visible(frame):
                    continue
                if locator.locate(frame, radius=52) is not None:
                    self._walk(locator, target.xz, correct=True)
                    break
        except RouteNavigationError as exc:
            if not self._can_drive():
                raise
            self.logger.warning(f"{target.marker.name} 回位失败: {exc}")
        self._wait_until(ready - 2)
        self._report.phase("local_check")
        for frame in self.loop(time_out=12, raise_if_time_out=False):
            if frame is None or self.is_loading_screen(frame):
                continue
            self._check_special(frame)
            if not read_boss_state(frame).present or not on_foot_attack_visible(frame):
                continue
            here = locator.locate(frame, radius=52)
            if here is not None and math.dist(here, target.xz) <= 25:
                return True
        return False

    def _wait_until(self, ready):
        delay = ready - self.active_time()
        if delay > 0:
            self._report.phase("wait")
            for _ in self.loop(time_out=delay, yield_frame=False, raise_if_time_out=False):
                self.sleep(min(0.5, max(0, ready - self.active_time())))

    def _visit(self, target: BossTarget, ready, previous):
        self._special = ShinyConfirmation()
        if previous and self._near_respawn(target, ready):
            before = Challenge(previous.remaining)
            self.log_info(f"{target.marker.name} local rematch")
        else:
            self._wait_until(ready)
            self._report.phase("map")
            before = self._inspect_target(target)
            self._report.before = before
            self.log_info(f"{target.marker.name} before {before}")
            if previous and before.remaining is None:
                raise MapUnavailableError(f"Lost daily counter: {target.marker.name}")
            if before.remaining == 0 or before.cooldown:
                return before, False
            self._approach_target(target, before)
        self._report.before = before
        self._report.phase("combat")
        self._fight()
        self._report.phase("verify")
        self._return_map_hud()
        after = self._inspect_target(target)
        self._report.after = after
        self.log_info(f"{target.marker.name} after {after}")
        if (
            after.remaining is None
            or (before.remaining is None and not (after.remaining == 4 and after.cooldown))
            or (before.remaining is not None and after.remaining != before.remaining - 1)
        ):
            raise MapUnavailableError(f"Unconfirmed kill: {target.marker.name}, {before} -> {after}")
        return after, True

    def _approach_target(self, target, before):
        try:
            self._travel(target)
        except TakeoffError as exc:
            # The amount of vertical movement is unknown. Never repeat the climb
            # in place. Re-read the same quota and return to the measured spawn.
            self.logger.warning(f"{target.marker.name} takeoff: {exc}")
            self._report.phase("map")
            current = self._inspect_target(target)
            if current != before or current.remaining is None:
                raise
            self._travel(target)

    def _circuit(self, targets, limit):
        # Rotate ready targets within each circuit. Only reserve a spot after
        # a confirmed kill: an initial cooldown does not put us at the boss.
        groups = {key: i for i, circuit in enumerate(CIRCUITS) for key in circuit}
        pending = [(0.0, groups[t.marker.id], t, 0, 0) for t in targets]
        self._report = BossReport(self, limit)
        stay = None
        failed = []
        skipped = []
        total = 0
        while pending or stay:
            rematch = stay is not None
            if stay:
                (ready, group, target, kills, waits), previous = stay
                stay = None
            else:
                previous = None
                now = self.active_time()
                entry = min(pending, key=lambda row: (max(now, row[0]), row[1]))
                pending.remove(entry)
                ready, group, target, kills, waits = entry
            name = self.tr(target.marker.name)
            self.info_set("当前首领", name)
            try:
                with self._report.visit(target, group, rematch):
                    state, killed = self._visit(target, ready, previous)
                    self._report.phase("return_hud")
                    self._return_map_hud()
                    self._report.row["result"] = (
                        "kill" if killed else ("capped" if state.remaining == 0 else "cooldown")
                    )
            except SpecialNearby as exc:
                skipped.append(name)
                self.info_set("特殊跳过首领", "、".join(skipped))
                self.log_info(f"发现特殊奇波，跳过首领 {name}（{exc}）")
                continue
            except (MapUnavailableError, RouteNavigationError) as exc:
                self.logger.warning(f"{name}: {exc}")
                failed.append(name)
                self._return_map_hud()
                continue
            if killed:
                kills += 1
                total += 1
                waits = 0
                self.info_set("已击败首领", total)
            else:
                waits += 1
            self.info_set("本日剩余挑战次数", f"{state.remaining}/5")
            if state.remaining == 0 or kills >= limit:
                continue
            # Do not wait for a daily reset or let a stale timer monopolise the run.
            if state.cooldown > 300 or waits >= 3:
                failed.append(name)
                continue
            due = self.active_time() + state.cooldown + 1
            entry = (due, group, target, kills, waits)
            # Use the same flight decision as _travel, even for direct waypoints.
            # A delayed respawn on a recheck must not send us to another boss.
            if (killed or rematch) and (target.climb > 0 or not pending):
                stay = entry, state
            else:
                pending.append(entry)
        if failed:
            # Unfinished bosses are a result, not an error: an unattended run must not be retried for them.
            names = "、".join(dict.fromkeys(failed))
            self.info_set("未完成首领", names)
            self.log_info(self.tr("以下首领未能完成: {names}").format(names=names))
        self._report.complete()
        return total

    def _difficulty_level(self, frame, region, numeral_region):
        names = self.lang.world_boss.difficulty_names
        values = {_label(b.name) for b in self.ocr(*region, frame=frame)}
        matches = [i for i, name in enumerate(names, 1) if _label(name) in values]
        if matches:
            return matches[0] if len(matches) == 1 else None
        # The glow in the preview often obscures the numeral. Keep the badge
        # as a fallback for higher tiers on the regional map.
        boxes = self.ocr(*numeral_region, frame=frame)
        if len(boxes) == 1:
            numeral = unicodedata.normalize("NFKC", boxes[0].name).strip()
            if numeral in LEVEL_NUMERALS[4:]:
                return LEVEL_NUMERALS.index(numeral) + 1
        return None

    def _map_difficulty(self, frame, area):
        level = self._difficulty_level(frame, (0.055, 0.134, 0.145, 0.182), (0.029, 0.135, 0.063, 0.18))
        if not level or not self._map_text(frame, "world_title", WORLD_BUTTON):
            return None
        titles = self.ocr(0.34, 0.015, 0.66, 0.085, frame=frame)
        if _named_box(titles, self._map_names("area", area)):
            return level

    def _difficulty_actions(self, frame):
        return self.ocr(0.38, 0.72, 0.62, 0.96, frame=frame)

    def _difficulty_menu(self, frame):
        level = self._difficulty_level(frame, (0.38, 0.308, 0.62, 0.38), (0.466, 0.274, 0.534, 0.324))
        if not level:
            return None
        lang = self.lang.world_boss
        actions = self._difficulty_actions(frame)
        if _named_box(actions, [lang.difficulty_locked]):
            return level, LOCKED_PREVIEW
        if button := _named_box(actions, [lang.difficulty_enable]):
            return level, button
        if _named_box(actions, [lang.difficulty_current]):
            return level, None

    def map_panel_visible(self, frame):
        if super().map_panel_visible(frame):
            return True
        # A known footer is enough to leave a preview, never to activate it.
        lang = self.lang.world_boss
        labels = [lang.difficulty_enable, lang.difficulty_current, lang.difficulty_locked]
        return _named_box(self._difficulty_actions(frame), labels) is not None

    def _open_difficulty(self, area):
        self.open_region_map(area.id)
        last = None
        for frame in self.loop(time_out=6, raise_if_time_out=False):
            level = self._map_difficulty(frame, area) if frame is not None else None
            if level and level == last:
                return level
            last = level
        raise MapUnavailableError(f"无法读取{area.name}地图等级")

    def _set_difficulty(self, area, goal):
        # The carousel previews adjacent levels. Only the regional map proves
        # activation, including after a delayed return from the success overlay.
        last = None
        next_input = 0
        for frame in self.loop(time_out=24, raise_if_time_out=False):
            if frame is None or self.is_loading_screen(frame):
                last = None
                continue
            level = self._map_difficulty(frame, area)
            menu = None if level else self._difficulty_menu(frame)
            locked = menu is not None and menu[1] is LOCKED_PREVIEW
            state = (level, menu[0] if menu else None, bool(menu and menu[1]), locked)
            if state != last:
                last = state
                continue
            if level == goal:
                self.log_info(f"{area.name}地图等级已确认 {goal}")
                return
            if locked:
                raise MapLockedError(f"{area.name}地图等级 {menu[0]} 尚未解锁，无法设置为 {goal}")
            if self.active_time() < next_input:
                continue
            h, w = frame.shape[:2]
            if level:
                self.click(round(w * 0.156), round(h * 0.159))
            elif menu:
                selected, enable = menu
                if selected != goal:
                    self.click(round(w * (0.03 if selected > goal else 0.97)), round(h * 0.55))
                elif enable:
                    self.click(enable)
                else:
                    self.send_key("esc", down_time=0.08)
            else:
                continue
            next_input = self.active_time() + 1.3
        raise MapUnavailableError(f"未能确认{area.name}地图等级 {goal}")

    def _restore_difficulty(self, area, original):
        try:
            if self._open_difficulty(area) != original:
                self._set_difficulty(area, original)
            self._return_map_hud()
            self.info_set(f"{area.name}已恢复等级", original)
        except Exception:
            self.logger.error(f"{area.name}地图等级恢复未确认，请检查原等级 {original}")
            raise

    @contextmanager
    def _boss_difficulties(self):
        goals = {}
        for area_id, (key, minimum) in DIFFICULTIES.items():
            goal = self.config_int(key, 2)
            if not minimum <= goal <= len(LEVEL_NUMERALS):
                raise ValueError(f"{key}应为 {minimum}–{len(LEVEL_NUMERALS)}")
            goals[area_id] = goal
        with ExitStack() as restore:
            for area_id, goal in goals.items():
                area = map_catalog()[area_id]
                original = self._open_difficulty(area)
                self.info_set(f"{area.name}原等级", original)
                if original != goal:
                    # Register before clicking in case verification itself fails.
                    restore.callback(self._restore_difficulty, area, original)
                    self._set_difficulty(area, goal)
            self._return_map_hud()
            yield

    def run(self):
        self._return_map_hud()
        limit = max(1, min(5, self.config_int("每个首领最多击败次数", 5)))
        self.info_set("已击败首领", 0)
        targets = {t.marker.id: t for t in boss_targets()}
        with self._boss_difficulties():
            self._circuit([targets[key] for circuit in CIRCUITS for key in circuit], limit)
