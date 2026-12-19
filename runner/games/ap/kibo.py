"""The daily special kibo scan with AzurPromilia-AutoPilot (APAP).

Steps: close leftovers, let ok-ap log in and reach the main screen, start APAP's
real engine through its local API, wait for the patrol of all configured maps,
read the finds as APAP's own window groups them, post them with pictures to Discord, close everything.

``scan`` does the daily scan. ``report_only`` needs no game: it starts APAP without its engine and
sends the report of the patrols it has saved, as a test.

Standard library only; the pictures are made by kibo_pictures.py under ok-ap's Python, which has Pillow.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import secrets
import shutil
import subprocess
import math
import time
import urllib.error
import urllib.request

OKAP_LOGIN_TASK = "ClaimDailyTask"   # short task; any task logs in and returns to main first
# Without -e ok-ap logs no "task finished" line and stays open. The task's last step is
# ui_ensure(page_main), so it is done when that is its last line and the log then stays quiet.
OKAP_TASK_LINE = re.compile(r" TaskExecutor (?:%s|ui_mixin):" % OKAP_LOGIN_TASK)
OKAP_DONE = "Page arrived: page_main"
OKAP_QUIET = 30
OKAP_ERROR = re.compile("以下任务未完成或失败|exception stopped|Start task failed")
OKAP_TIMEOUT = 15 * 60

APAP_PORT = 8776
APAP_START_TIMEOUT = 90
GATES_TIMEOUT = 180
PATROL_TIMEOUT = 110 * 60           # AUTO-MAS cuts the script off at 120 minutes
POLL = 15
IDLE_POLLS = 4                      # engine counted as finished after this many idle polls in a row
# A map with a result from this patrol counts as done, also when APAP reports skipped routes or a
# stuck waypoint (outcome not "success"). Such a map is "not clean": its reason goes into the
# final line and into the find message. Only a map with no result is a failure.
NO_RESULT = "no result"

GAME_PROCESSES = ("AzurPromilia.exe", "AzurPromiliaJP.exe")
PICTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kibo_pictures.py")

# Set by configure(): where things are on this machine, and where log lines go.
OKAP_ROOT = OKAP_PYTHON = OKAP_LOG = APAP_ROOT = APAP_EXE = REPORT = ARCHIVE = ""
OPTIONS: dict = {}  # discord_webhook, notify_when_empty
_say = print


def configure(okap_path, okap_python, apap_path, data_dir, options, say):
    """``data_dir`` gets ``report`` (the last report's working files) and ``archive``
    (every icon crop of every patrol, kept for labelling later)."""
    global OKAP_ROOT, OKAP_PYTHON, OKAP_LOG, APAP_ROOT, APAP_EXE, REPORT, ARCHIVE, OPTIONS, _say
    OKAP_ROOT, OKAP_PYTHON = str(okap_path), str(okap_python)
    OKAP_LOG = os.path.join(OKAP_ROOT, "logs", "ok-script.log")
    APAP_ROOT = str(apap_path)
    APAP_EXE = os.path.join(APAP_ROOT, "APAP-实机.exe")
    REPORT, ARCHIVE = os.path.join(str(data_dir), "report"), os.path.join(str(data_dir), "archive")
    OPTIONS, _say = dict(options), say


class Failure(Exception):
    pass


def log(text):
    _say(text)


def short(value, limit=500):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return text if len(text) <= limit else text[:limit] + "..."


def settings():
    return OPTIONS


# ---------------------------------------------------------------- processes

def taskkill(*args):
    return subprocess.run(["taskkill", "/F", *args], capture_output=True, text=True).returncode == 0


def processes():
    """Every process as {ProcessId, ParentProcessId, Name, ExecutablePath}."""
    command = ("[Console]::OutputEncoding = [Text.Encoding]::UTF8; Get-CimInstance Win32_Process | "
               "Select-Object ProcessId, ParentProcessId, Name, ExecutablePath | ConvertTo-Json -Compress")
    try:
        done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
                              capture_output=True, timeout=60)
        found = json.loads(done.stdout.decode("utf-8", "replace"))
        return found if isinstance(found, list) else [found]
    except Exception as error:
        log(f"could not list processes: {type(error).__name__}")
        return []


def game_running():
    names = {name.lower() for name in GAME_PROCESSES}
    return any(str(p.get("Name", "")).lower() in names for p in processes())


def close_game():
    closed = [name for name in GAME_PROCESSES if taskkill("/IM", name)]
    if closed:
        log("closed game: " + ", ".join(closed))
    return bool(closed)


def stop_tree(roots, what):
    """Stop the given pids and everything they started, except the game.

    Not taskkill /T: ok-ap starts the game, and the game has to stay open.
    """
    table = processes()
    keep = {name.lower() for name in GAME_PROCESSES}
    pids = [pid for pid in roots if pid]
    for pid in pids:                # the list grows while children are found
        pids += [p["ProcessId"] for p in table if p.get("ParentProcessId") == pid
                 and p["ProcessId"] not in pids and str(p.get("Name", "")).lower() not in keep]
    alive = {p["ProcessId"] for p in table} or set(pids)
    stopped = [pid for pid in pids if pid in alive and taskkill("/PID", str(pid))]
    if stopped:
        log(f"stopped {what} ({len(stopped)} processes)")
    return bool(stopped)


def stop_okap(process=None):
    """Stop ok-ap: the process started here and any python running from ok-ap's folder."""
    prefix = OKAP_ROOT.lower() + "\\"
    roots = [p["ProcessId"] for p in processes() if str(p.get("ExecutablePath") or "").lower().startswith(prefix)]
    if process is not None and process.poll() is None:
        roots.append(process.pid)
    return stop_tree(roots, "ok-ap")


def stop_apap(process=None):
    stopped = stop_tree([process.pid], "AutoPilot") if process is not None and process.poll() is None else False
    if taskkill("/IM", os.path.basename(APAP_EXE)):
        log("closed AutoPilot")
        stopped = True
    return stopped


# ---------------------------------------------------------------- ok-ap login

def login_with_okap():
    offset = os.path.getsize(OKAP_LOG) if os.path.exists(OKAP_LOG) else 0
    log(f"starting ok-ap task {OKAP_LOGIN_TASK} to log in; the game stays open")
    # No -e: ok-ap must leave the game open. The task is named by class; positions change between versions.
    process = subprocess.Popen([OKAP_PYTHON, "main.py", "-t", OKAP_LOGIN_TASK], cwd=OKAP_ROOT,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    started = time.time()
    last_beat = started
    last_line, last_line_at, worked = "", started, False
    try:
        while time.time() - started < OKAP_TIMEOUT:
            time.sleep(5)
            if os.path.exists(OKAP_LOG):
                size = os.path.getsize(OKAP_LOG)
                if size < offset:           # log was rotated
                    offset = 0
                with open(OKAP_LOG, "rb") as handle:
                    handle.seek(offset)
                    new = handle.read()
                new = new[:new.rfind(b"\n") + 1]          # whole lines only
                offset += len(new)
                new = new.decode("utf-8", "replace")
                error = OKAP_ERROR.search(new)
                if error:
                    raise Failure(f"ok-ap login failed: {error.group(0)}")
                for line in new.splitlines():
                    if OKAP_TASK_LINE.search(line):
                        last_line, last_line_at = line, time.time()
                        worked = worked or f" {OKAP_LOGIN_TASK}:" in line
                if worked and OKAP_DONE in last_line and time.time() - last_line_at >= OKAP_QUIET:
                    log(f"ok-ap finished its task after {int(time.time() - started)} s; game is at the main screen")
                    break
            if process.poll() is not None:
                raise Failure(f"ok-ap ended early with code {process.returncode}")
            if time.time() - last_beat > 60:
                log("waiting for ok-ap")
                last_beat = time.time()
        else:
            raise Failure("ok-ap did not finish within 15 minutes")
    finally:
        stop_okap(process)
    time.sleep(3)
    if not game_running():
        raise Failure("the game closed together with ok-ap")


# ---------------------------------------------------------------- APAP API

class Api:
    def __init__(self, port, token):
        self.base = f"http://127.0.0.1:{port}"
        self.token = token
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def call(self, method, path, body=None, timeout=30):
        data = None if body is None else json.dumps(body).encode()
        if method == "POST" and data is None:
            data = b"{}"
        request = urllib.request.Request(self.base + path, data=data, method=method, headers={
            "X-Kibo-Token": self.token, "Content-Type": "application/json"})
        try:
            with self.opener.open(request, timeout=timeout) as response:
                raw = response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", "replace")[:300]
            raise Failure(f"AutoPilot {method} {path} answered {error.code}: {detail}")
        except (OSError, ValueError) as error:
            raise Failure(f"AutoPilot {method} {path} did not answer: {type(error).__name__}")
        answer = json.loads(raw) if raw.strip() else {}
        return answer if isinstance(answer, dict) else {"data": answer}

    def get(self, path):
        return self.call("GET", path)

    def post(self, path, body=None):
        return self.call("POST", path, body)


def start_apap(real=True):
    token = secrets.token_hex(16)
    env = dict(os.environ, KIBO_TOKEN=token)
    log("starting AutoPilot (%s, no window)" % ("real engine" if real else "no engine, saved data only"))
    try:
        process = subprocess.Popen([APAP_EXE, *(["--real"] if real else []), "--serve-only", "--port", str(APAP_PORT)],
                                   cwd=APAP_ROOT, env=env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as error:
        raise Failure(f"AutoPilot could not be started (administrator rights?): {error}")
    api = Api(APAP_PORT, token)
    deadline = time.time() + APAP_START_TIMEOUT
    health = None
    while time.time() < deadline and health is None:
        if process.poll() is not None:
            raise Failure(f"AutoPilot ended at start with code {process.returncode}")
        try:
            health = api.get("/api/health")
        except Failure:
            time.sleep(2)
    if health is None:
        raise Failure("AutoPilot's API did not come up")
    log("AutoPilot is up: " + short({k: v for k, v in health.items() if k != "build"}))
    if real and health.get("simulate"):
        raise Failure("AutoPilot started in demo mode, not the real engine")
    return process, api


def wait_for_gates(api):
    """/api/gates answers {"rows": [{"name", "ok", "text"}, ...]}; every row has to be ok."""
    deadline = time.time() + GATES_TIMEOUT
    blocked = last = None
    while time.time() < deadline:
        rows = api.get("/api/gates").get("rows") or []
        blocked = [f"{row.get('name')} ({row.get('text')})" for row in rows if not row.get("ok")]
        if rows and not blocked:
            log(f"all {len(rows)} start checks passed: " + short(rows, 800))
            return
        if blocked != last:
            log("start checks waiting: " + short("; ".join(blocked) or "no rows", 800))
            last = blocked
        time.sleep(5)
    raise Failure("AutoPilot start checks not passed: " + short("; ".join(blocked or ["no answer"]), 400))


def as_epoch(value):
    if isinstance(value, (int, float)):
        return float(value) / (1000 if value > 1e11 else 1)
    try:
        return dt.datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def expected_maps(api):
    """Maps with routes selected for the full patrol, in APAP's saved config."""
    try:
        selections = api.get("/api/config/schema").get("map_route_selections") or {}
        return [mid for mid, routes in selections.items() if routes]
    except Failure as error:
        log(f"could not read the map selection: {error}")
        return []


def fresh_result(api, mid, started):
    """The map's last result if it belongs to this patrol, else None."""
    last = api.get(f"/api/maps/{mid}/last-result").get("result")
    if isinstance(last, dict) and (started is None or as_epoch(last.get("finished_at")) >= started - 5):
        return last
    return None


def patrol(api, maps):
    started = time.time()
    answer = api.post("/api/engine/start")
    log("engine start: " + short(answer))
    if answer.get("ok") is False:
        raise Failure(f"AutoPilot refused to start: {answer.get('error')}")
    phase = None
    idle = 0
    seen_running = False
    all_done_at = None
    last_beat = started
    while time.time() - started < PATROL_TIMEOUT:
        time.sleep(POLL)
        snapshot = api.get("/api/snapshot").get("snapshot") or {}
        if snapshot.get("boot_error"):
            raise Failure(f"AutoPilot engine error: {snapshot['boot_error']}")
        if snapshot.get("phase") != phase:
            phase = snapshot.get("phase")
            log(f"phase: {phase} (running={snapshot.get('running')}, paused={snapshot.get('paused')}, "
                f"elapsed={snapshot.get('elapsed')})")
            last_beat = time.time()
        minutes = int(time.time() - started) // 60
        if snapshot.get("running") or snapshot.get("paused") or snapshot.get("preparing"):
            seen_running = True
            idle = 0
        else:
            idle += 1
            if idle >= IDLE_POLLS and (seen_running or time.time() - started > 120):
                log(f"patrol ended after {minutes} min (engine idle): " + short(snapshot))
                return started
        # The engine may stay "running" after the last map; the maps' results tell the end too.
        if maps and all_done_at is None and all(fresh_result(api, mid, started) for mid in maps):
            all_done_at = time.time()
            log("every map has reported its result")
        if all_done_at and time.time() - all_done_at > 60:
            log(f"patrol ended after {minutes} min (all maps done): " + short(snapshot))
            return started
        if time.time() - last_beat > 60:
            log(f"patrol running, {minutes} min")
            last_beat = time.time()
    raise Failure("patrol did not finish in time")


def finds_of_run(data, run_id):
    """The finds of one patrol as APAP's window lists them: its groups, not the raw sightings.

    A raw sighting is one tracked icon or far marker, so one kibo seen from three sides is three of
    them. APAP merges them into groups; a group counts for this patrol when one of its members does.
    Each find is the group with "raw_record" and "source_file" of its representative sighting.

    Left out, as in APAP's window: a group that rests only on a far marker in the world view
    (world_sp_*, no minimap icon). It is the first far sight of a kibo that is listed anyway once
    its icon shows, with a position tens of metres off. 疑似 covers APAP's own suspected mark and
    an icon it kept only as a candidate.
    """
    sightings = {s.get("ref"): s for s in data.get("sightings") or []}
    groups = data.get("groups")
    if groups is None:                  # an APAP without groups: every sighting is its own find
        groups = [s for s in sightings.values() if s.get("run_id") == run_id]
    finds = []
    for group in groups:
        runs = {m.get("run_id") for m in group.get("members") or []} | {group.get("run_id")}
        if run_id not in runs or group.get("dismissed"):
            continue
        chosen = sightings.get(group.get("representative_ref")) or sightings.get(group.get("ref")) or group
        find = dict(group)
        find["raw_record"] = raw = chosen.get("raw_record") or group.get("raw_record") or {}
        if str(raw.get("source") or "minimap") != "minimap":
            continue
        find["suspected"] = bool(group.get("suspected") or str(raw.get("classification")).endswith("_candidate"))
        find["source_file"] = (chosen.get("source_provenance") or {}).get("file")
        finds.append(find)
    return finds


def archive(mid, sightings, finds):
    """Keep the icon crops of a patrol: APAP holds only its latest run, and they may be labelled later.

    Per minimap icon of the run, also one merged into another find: archive\\<day>\\<map>_<run>_<icon>
    _patch32.png (the 32 px icon) and _minimap.jpg (the minimap crop), and a line in archive\\index.jsonl
    with what APAP said about it. An icon already archived is skipped. A failure only goes to the log.
    """
    try:
        reported = {(f.get("raw_record") or {}).get("id") for f in finds}
        kept = 0
        for sighting in sightings:
            raw = sighting.get("raw_record") or {}
            images = raw.get("images") or {}
            source = (sighting.get("source_provenance") or {}).get("file")
            if str(raw.get("source") or "minimap") != "minimap" or not images.get("patch32") or not source:
                continue
            day = dt.datetime.fromtimestamp(sighting.get("first_seen") or time.time()).strftime("%Y-%m-%d")
            stem = f"{mid}_{str(sighting.get('run_id'))[:8]}_{raw.get('id')}"
            folder = os.path.join(ARCHIVE, day)
            if any(os.path.exists(os.path.join(folder, stem + ending)) for ending in ("_patch32.png", "_minimap.jpg")):
                continue
            os.makedirs(folder, exist_ok=True)
            for kind, ending in (("patch32", "_patch32.png"), ("minimap", "_minimap.jpg")):
                path = os.path.join(os.path.dirname(source), images.get(kind) or "")
                if os.path.isfile(path):
                    shutil.copyfile(path, os.path.join(folder, stem + ending))
            icon = raw.get("icon") or {}
            line = {"day": day, "map": mid, "run_id": sighting.get("run_id"), "icon": raw.get("id"),
                    "files": f"{day}/{stem}", "reported": raw.get("id") in reported,
                    "classification": raw.get("classification"), "suspected": bool(raw.get("suspected")),
                    "confidence": icon.get("confidence"), "observations": raw.get("observations"),
                    "box_in_minimap": (raw.get("minimap_geometry") or {}).get("icon_box_local"),
                    "position": sighting.get("position") or sighting.get("estimated_position"),
                    "species": species(sighting), "label": None}
            with open(os.path.join(ARCHIVE, "index.jsonl"), "a", encoding="utf-8") as handle:
                handle.write(json.dumps(line, ensure_ascii=False) + "\n")
            kept += 1
        if kept:
            log(f"map {mid}: {kept} icon crops archived")
    except Exception as error:
        log(f"map {mid}: icon crops could not be archived: {type(error).__name__}: {error}")


def collect(api, started, maps):
    """Per map of this patrol: its outcome and its finds. started None takes any saved result."""
    names = {m.get("id"): m.get("name") for m in api.get("/api/maps").get("maps") or []}
    results = []
    for mid in maps or list(names):
        last = fresh_result(api, mid, started)
        if last is None:
            if maps:
                results.append({"id": mid, "name": names.get(mid) or mid, "outcome": NO_RESULT,
                                "reason": "", "sightings": []})
                log(f"map {mid}: no result from this patrol")
            continue
        data = api.get(f"/api/maps/{mid}/sightings").get("data") or {}
        run = last.get("run_id")
        found = finds_of_run(data, run)
        raw = sum(1 for s in data.get("sightings") or [] if s.get("run_id") == run)
        results.append({"id": mid, "name": names.get(mid) or mid, "outcome": last.get("outcome"),
                        "reason": last.get("reason"), "sightings": found})
        archive(mid, [s for s in data.get("sightings") or [] if s.get("run_id") == run], found)
        log(f"map {mid}: {last.get('outcome')} ({last.get('reason')}), run {run}, "
            f"{int(last.get('elapsed_seconds') or 0) // 60} min, {len(found)} 特殊奇波 "
            f"(from {raw} raw sightings)")
    return results


# ---------------------------------------------------------------- message

SPECIES_RADIUS = 80                 # map units; a find without a bound site is named after the nearest habitat


def habitat_catalog(mid, cache={}):
    """APAP's own habitat tables for a map: ({site id or number: [species names]}, [(x, y, [names])])."""
    if mid not in cache:
        by_site, spots = {}, []
        try:
            folder = os.path.join(APAP_ROOT, "assets", "map")
            with open(os.path.join(folder, "habitats", f"{mid}.json"), encoding="utf-8") as handle:
                for habitat in json.load(handle).get("habitats") or []:
                    names = [s.get("name") for s in habitat.get("species") or [] if s.get("name")]
                    if not names:
                        continue
                    spots.append((*habitat.get("position", [0, 0])[:2], names))
                    for site in habitat.get("site_ids") or []:
                        by_site[str(site).rsplit(":", 1)[-1]] = names
            with open(os.path.join(folder, "fixed_sites", f"{mid}.json"), encoding="utf-8") as handle:
                for site in json.load(handle).get("sites") or []:
                    if site.get("kind") == "habitat" and site.get("name"):
                        by_site[str(site.get("site_id"))] = [site["name"]]
        except Exception as error:
            log(f"could not read AutoPilot's habitat tables for {mid}: {type(error).__name__}")
        cache[mid] = (by_site, spots)
    return cache[mid]


def species(sighting):
    """Likely species of a find. APAP does not classify finds; like its map view, this names the
    habitat the find was bound to, or else the nearest habitat. Ends with ? when it is only the nearest."""
    by_site, spots = habitat_catalog(sighting.get("map_id"))
    raw = sighting.get("raw_record") or {}
    sites = raw.get("region_site_ids") or ([raw["fixed_site_id"]] if raw.get("fixed_site_id") else [])
    names = []
    for site in sites:
        site = str(site)
        for name in by_site.get(site) or by_site.get(re.split(r"%3A|:", site)[-1]) or []:
            if name not in names:
                names.append(name)
    if names:
        return "/".join(names)
    position = sighting.get("position") or sighting.get("estimated_position")
    if position and spots:
        x, y, near = min(spots, key=lambda s: (s[0] - position[0]) ** 2 + (s[1] - position[1]) ** 2)
        if (x - position[0]) ** 2 + (y - position[1]) ** 2 <= SPECIES_RADIUS ** 2:
            return "/".join(near) + "?"
    return ""


COMPASS = "北 东北 东 东南 南 西南 西 西北".split()


def teleports(mid, cache={}):
    """APAP's teleport table for a map: ([(name, x, y)], map units per metre). Same units as the finds."""
    if mid not in cache:
        points, scale = [], None
        try:
            path = os.path.join(APAP_ROOT, "assets", "map", "official_tables", "map_scale_and_tp.json")
            with open(path, encoding="utf-8") as handle:
                table = (json.load(handle).get("maps") or {}).get(mid) or {}
            scale = table.get("px_per_meter_x")
            for kind, mark in (("teleports", ""), ("boss_teleports", "（Boss 传送）")):
                for point in table.get(kind) or []:
                    x, y = point.get("landing_map_x"), point.get("landing_map_y")
                    if x is not None and y is not None and not point.get("cross_map"):
                        points.append(((point.get("name") or "传送点") + mark, x, y))
        except Exception as error:
            log(f"could not read AutoPilot's teleport table for {mid}: {type(error).__name__}")
        cache[mid] = (points, scale)
    return cache[mid]


def place(sighting):
    """Where a find is: (position or None, nearest teleport (name, x, y) or None, words for the message)."""
    position = sighting.get("position") or sighting.get("estimated_position")
    if not position:
        return None, None, "位置未知"
    tag = "" if sighting.get("position") else "约 "
    points, scale = teleports(sighting.get("map_id"))
    if not points:
        return position, None, f"{tag}x {position[0]:.0f}, y {position[1]:.0f}"
    near = min(points, key=lambda p: (p[1] - position[0]) ** 2 + (p[2] - position[1]) ** 2)
    dx, dy = position[0] - near[1], position[1] - near[2]           # y grows to the north
    metres = math.hypot(dx, dy) / (sighting.get("units_per_meter") or scale or 1)
    compass = COMPASS[round(math.degrees(math.atan2(dx, dy)) / 45) % 8]
    return position, near, f"{near[0]} {tag}{compass} {metres:.0f} m"


def describe(sighting, map_name):
    """One line of the message: map, species, 疑似 mark, nearest teleport with direction and distance."""
    parts = [map_name, species(sighting) or "未知奇波"]
    if sighting.get("suspected"):
        parts.append("疑似")
    parts.append(place(sighting)[2])
    return " · ".join(parts)


def pictures(results):
    """{find number: path of its picture}; empty when they cannot be made.

    A picture shows the find and the nearest teleport on the map, and APAP's saved crop with the icon
    it took for a special kibo framed. Made by apap_pictures.py under ok-ap's Python, which has Pillow.
    """
    spec = {"folder": REPORT, "maps": {}, "finds": []}
    number = 0
    for result in results:
        mid = result["id"]
        base = os.path.join(APAP_ROOT, "assets", "map", f"{mid}.png")
        if os.path.exists(base):
            spec["maps"][mid] = base
        for sighting in result["sightings"]:
            number += 1
            position, near, _ = place(sighting)
            raw = sighting.get("raw_record") or {}
            images = raw.get("images") or {}
            name = images.get("minimap") or images.get("world_buoy")
            evidence = box = None
            if name and sighting.get("source_file"):
                evidence = os.path.join(os.path.dirname(sighting["source_file"]), name)
                if not os.path.exists(evidence):
                    evidence = None
                elif name == images.get("minimap") and str(raw.get("source") or "minimap") == "minimap":
                    box = (raw.get("minimap_geometry") or {}).get("icon_box_local")
            spec["finds"].append({"key": str(number), "map": mid, "pos": position,
                                  "tp": list(near[1:]) if near else None, "evidence": evidence, "box": box})
    try:
        os.makedirs(REPORT, exist_ok=True)
        spec_path, out_path = os.path.join(REPORT, "spec.json"), os.path.join(REPORT, "pictures.json")
        with open(spec_path, "w", encoding="utf-8") as handle:
            json.dump(spec, handle, ensure_ascii=False)
        for name in os.listdir(REPORT):         # nothing of an earlier report may be sent again
            if name == "pictures.json" or name.startswith("find_"):
                os.remove(os.path.join(REPORT, name))
        done = subprocess.run([OKAP_PYTHON, PICTURES, spec_path, out_path], capture_output=True, timeout=300)
        for line in done.stdout.decode("utf-8", "replace").splitlines()[-10:]:
            log("pictures: " + short(line, 300))
        with open(out_path, encoding="utf-8") as handle:
            return json.load(handle)
    except Exception as error:
        log(f"pictures could not be made, the message goes without them: {type(error).__name__}: {error}")
        return {}


def not_clean(results):
    """Maps that were patrolled but not cleanly, as (result, note)."""
    found = []
    for result in results:
        if result["outcome"] != NO_RESULT and str(result["outcome"]).lower() != "success":
            reason = str(result["reason"] or result["outcome"])
            note = "有航线被跳过" if "skipped" in reason or "跳过" in reason else "巡航不完整"
            found.append((result, f"{note}（{short(reason, 200)}）"))
    return found


MAP_COLOURS = (0x3BA55D, 0x5865F2, 0xE67E22, 0x9B59B6)     # card colour per map, in patrol order


def message(results):
    """The message: (text, cards, log lines).

    The text has the count and the finds grouped by map, a number and a species each. A card is
    one find for Discord (number, map, species; its picture is put in later). The log lines keep
    the nearest teleport, direction and distance, which the message leaves to the picture.
    """
    total = sum(len(r["sightings"]) for r in results)
    day = dt.datetime.now()
    text, cards, lines = [f"**蓝色星原 奇波巡航 · {day.month}月{day.day}日 · 特殊奇波 ×{total}**"], [], []
    number = 0
    for index, result in enumerate(results):
        names = []
        for sighting in result["sightings"]:
            number += 1
            name = (species(sighting) or "未知奇波") + ("（疑似）" if sighting.get("suspected") else "")
            names.append(f"`{number}` {name}")
            cards.append({"title": f"{number} · {result['name']} · {name}",
                          "color": MAP_COLOURS[index % len(MAP_COLOURS)]})
            _, near, words = place(sighting)
            if near:                    # the blue square of the picture: its name and the distance
                cards[-1]["footer"] = {"text": f"蓝点：{near[0]} · {words.rsplit(' ', 2)[-2]} m"}
            lines.append(f"{number}. {describe(sighting, result['name'])}")
        if names:
            text += [f"**{result['name']}**（{len(names)}）"] + names
    # the reason stays in the log; the message only says that something was skipped
    notes = [f"{result['name']}：{note.split('（')[0]}" for result, note in not_clean(results)]
    return "\n".join(text + notes), cards, lines + notes


def notify(text, cards=(), files=()):
    """Post one message to the Discord webhook of settings.toml [ap.kibo]: text, up to 10 cards, their pictures."""
    url = settings().get("discord_webhook")
    if not url:
        log("no discord_webhook in settings.toml [ap.kibo]; message not sent")
        return
    if len(text) > 1900:                # Discord takes 2000 characters
        text = text[:1900] + "\n…"
    boundary = secrets.token_hex(16)
    part = lambda head, data: (f"--{boundary}\r\nContent-Disposition: form-data; {head}\r\n\r\n".encode()
                               + data + b"\r\n")
    body = part('name="payload_json"\r\nContent-Type: application/json',
                json.dumps({"content": text, "embeds": list(cards)}, ensure_ascii=False).encode("utf-8"))
    for index, path in enumerate(files):
        with open(path, "rb") as handle:
            body += part(f'name="files[{index}]"; filename="{os.path.basename(path)}"\r\nContent-Type: image/jpeg',
                         handle.read())
    body += f"--{boundary}--\r\n".encode()
    request = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": f"multipart/form-data; boundary={boundary}", "User-Agent": "game-runner"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            log(f"message sent ({response.status}, {len(cards)} cards, {len(files)} pictures)")
    except urllib.error.HTTPError as error:
        log(f"message refused ({error.code}): {short(error.read().decode('utf-8', 'replace'), 200)}")
    except Exception as error:
        log(f"message could not be sent: {type(error).__name__}")


def report(results, prefix=""):
    """Log the finds and post them: the grouped list, then one card with its picture per find."""
    text, cards, lines = message(results)
    for line in lines:
        log("found: " + line)
    made = pictures(results)
    files = []
    for number, card in enumerate(cards, 1):
        path = made.get(str(number))
        if path and os.path.exists(path):
            card["image"] = {"url": "attachment://" + os.path.basename(path)}
            files.append((number, path))
    for start in range(0, len(cards), 10):          # Discord takes 10 cards a message
        attached = [path for number, path in files if start < number <= start + 10]
        notify(prefix + text if start == 0 else "（续）", cards[start:start + 10], attached)
        time.sleep(2)


def report_only():
    """Send the report of the patrols APAP has saved, without the game or a patrol. Returns (ok, summary)."""
    apap = None
    try:
        log("=== kibo report test start ===")
        name = os.path.basename(APAP_EXE).lower()
        if any(str(p.get("Name", "")).lower() == name for p in processes()):
            raise Failure("AutoPilot is open; close it first (the test does not close a window in use)")
        apap, api = start_apap(real=False)
        results = collect(api, None, expected_maps(api))
        total = sum(len(r["sightings"]) for r in results)
        if total:
            report(results, "`测试` ")
        outcome = True, f"report test: {len(results)} maps, {total} 特殊奇波"
    except Exception as error:
        outcome = False, f"report test failed: {type(error).__name__}: {error}"
    if apap is not None:                # only the AutoPilot started here; never a window that was open
        stop_apap(apap)
    return outcome


def close_all():
    """Nothing may stay open: AutoPilot, ok-ap, the game."""
    stop_apap()
    stop_okap()
    return close_game()


def scan():
    """The daily scan. Returns (ok, summary); never raises."""
    apap = None
    api = None
    try:
        log("=== kibo scan start ===")
        if close_all():
            time.sleep(5)
        login_with_okap()
        apap, api = start_apap()
        wait_for_gates(api)
        maps = expected_maps(api)
        log("maps to patrol: " + (", ".join(maps) or "unknown"))
        started = patrol(api, maps)
        results = collect(api, started, maps)
        if not results:
            raise Failure("patrol ended but no map reported a result")
        failed = [r for r in results if r["outcome"] == NO_RESULT]
        partial = [f"{r['id']}: {note}" for r, note in not_clean(results)]
        total = sum(len(r["sightings"]) for r in results)
        if total:
            report(results)
        elif settings().get("notify_when_empty"):
            notify("**蓝色星原 奇波巡航**\n今天没有发现特殊奇波")
        if failed:
            raise Failure("; ".join(f"{r['id']}: no result from this patrol" for r in failed))
        outcome = True, f"{len(results)} maps, {total} 特殊奇波" + "".join(f"; {p}" for p in partial)
    except Failure as error:
        outcome = False, str(error)
    except Exception as error:
        outcome = False, f"{type(error).__name__}: {error}"
    try:
        if api is not None:
            try:
                log("engine stop: " + short(api.post("/api/engine/stop").get("snapshot")))
            except Exception:
                pass
        stop_apap(apap)
        stop_okap()
        close_game()
    except Exception as error:
        log(f"cleanup problem: {type(error).__name__}: {error}")
    return outcome
