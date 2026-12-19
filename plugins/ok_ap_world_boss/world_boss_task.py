"""Run a circuit of overworld challenges, confirming each kill on the map."""

import csv
import math
from contextlib import contextmanager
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
    _named_box,
)
from src.core.user_data import REPORTS_DIR
from .world_boss import BossTarget, boss_targets
from src.icons import Icons
from src.image.combat_hud import on_foot_attack_visible, read_boss_state
from src.image.kibo_hunt import has_kibo_target_lock
from src.image.map_location import locate_map_view
from src.image.route_navigation import MinimapLocator
from src.route.navigation import FlightControl, RouteKeys, RouteNavigationError
from src.route.store import RoutePose
from src.route.task import BaseRouteTask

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
            "result": "interrupted",
            "error": "",
        }
        try:
            yield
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


class BossEncountered(Exception):
    """Stop walking and release route keys before combat takes control."""


class TakeoffError(RouteNavigationError):
    """The initial climb could not be measured at the departure point."""


class WorldBossTask(BaseRouteTask):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.name = "地图首领讨伐"
        self.description = self.tr("轮流挑战地图首领，跳过已达每日上限的目标。请预先选择飞行坐骑。")
        self.icon = Icons.Task
        self.default_config = {"每个首领最多击败次数": 5}
        self.config_type = {"每个首领最多击败次数": {"min": 1, "max": 5, "step": 1}}
        self._approaching = False

    def _inspect_frame(self, frame):
        if frame is None:
            return
        if self._approaching and read_boss_state(frame).present and on_foot_attack_visible(frame):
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

    def _walk(self, locator, goal):
        self._approaching = True
        try:
            here = self._resting_position(locator)
            if math.dist(here, goal) > 4:
                with RouteKeys(self.executor.interaction, self._can_drive) as keys:
                    self._follow_line(
                        locator,
                        [RoutePose(here, False), RoutePose(goal, False)],
                        keys,
                        align_departure=True,
                        arrival_radius=4,
                    )
        except BossEncountered:
            pass
        finally:
            self._approaching = False

    def _fight(self):
        combat = Combat(self, auto_lock_by_default=True)
        deadline = self.active_time() + 180
        combat.combat_end_condition = lambda: self.active_time() >= deadline
        for frame in self.loop(time_out=15, raise_if_time_out=False):
            if frame is None or not read_boss_state(frame).present or not on_foot_attack_visible(frame):
                continue
            if combat.combat_once(raise_if_not_found=False):
                self.log_info(str(combat.last_result))
                return
        raise RouteNavigationError(self.tr("未能确认首领进入战斗。"))

    def _near_respawn(self, target):
        self._report.phase("local_check")
        self._return_map_hud()
        locator = MinimapLocator(target.area, target.xz)
        for frame in self.loop(time_out=5, raise_if_time_out=False):
            if frame is None or self.is_loading_screen(frame):
                continue
            if not read_boss_state(frame).present or not on_foot_attack_visible(frame):
                continue
            here = locator.locate(frame, radius=52)
            if here is not None and math.dist(here, target.xz) <= 25:
                return True
        return False

    def _visit(self, target: BossTarget, *, rematch=False):
        before = self._inspect_target(target)
        self._report.before = before
        self.log_info(f"{target.marker.name} before {before}")
        if before.remaining == 0 or before.cooldown:
            return before, False
        if rematch and before.remaining is None:
            raise MapUnavailableError(f"Lost daily counter: {target.marker.name}")
        if rematch and self._near_respawn(target):
            self.log_info(f"{target.marker.name} local rematch")
        else:
            if rematch:
                # The panel was closed to check the HUD. Reacquire it for travel.
                self._report.phase("map")
                before = self._inspect_target(target)
                self._report.before = before
                if before.remaining is None:
                    raise MapUnavailableError(f"Lost daily counter: {target.marker.name}")
                if before.remaining == 0 or before.cooldown:
                    return before, False
            self._approach_target(target, before)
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
        total = 0
        while pending or stay:
            rematch = stay is not None
            if stay:
                ready, group, target, kills, waits = stay
                stay = None
            else:
                now = self.active_time()
                entry = min(pending, key=lambda row: (max(now, row[0]), row[1]))
                pending.remove(entry)
                ready, group, target, kills, waits = entry
            name = self.tr(target.marker.name)
            self.info_set("当前首领", name)
            try:
                with self._report.visit(target, group, rematch):
                    delay = ready - self.active_time()
                    if delay > 0:
                        for _ in self.loop(time_out=delay, yield_frame=False, raise_if_time_out=False):
                            self.sleep(min(0.5, max(0, ready - self.active_time())))
                    self._report.phase("map")
                    state, killed = self._visit(target, rematch=rematch)
                    self._report.phase("return_hud")
                    self._return_map_hud()
                    self._report.row["result"] = (
                        "kill" if killed else ("capped" if state.remaining == 0 else "cooldown")
                    )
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
                stay = entry
            else:
                pending.append(entry)
        if failed:
            # Unfinished bosses are a result, not an error: an unattended run must not be retried for them.
            names = "、".join(dict.fromkeys(failed))
            self.info_set("未完成首领", names)
            self.log_info(self.tr("以下首领未能完成: {names}").format(names=names))
        self._report.complete()
        return total

    def run(self):
        self._return_map_hud()
        limit = max(1, min(5, self.config_int("每个首领最多击败次数", 5)))
        self.info_set("已击败首领", 0)
        targets = {t.marker.id: t for t in boss_targets()}
        self._circuit([targets[key] for circuit in CIRCUITS for key in circuit], limit)
