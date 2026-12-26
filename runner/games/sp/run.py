"""Apply daily Sheet options for one ok-sp run and record the result."""

import datetime as dt
import shutil
from tempfile import mkdtemp

from ...core.overlay import ConfigOverlay
from ...core.process import save_screenshot
from ...core.runlog import RunLog
from ...core.notify import notify_review
from ...core.sheet import SheetStore
from . import oksp, sheet
from .settings import Settings


def archive_pending(settings: Settings) -> str:
    """Move active daily records into a separate directory for each reviewed run."""
    configs = settings.oksp_path / "configs"
    records = [p for p in configs.iterdir() if p.is_file() and
               (p.match("daily-pending-*.json") or p.name in ("daily-pending.json", "estate-pending.txt"))]
    if not records:
        return "无待归档文件"
    root = settings.root / "state" / "sp-pending"
    root.mkdir(parents=True, exist_ok=True)
    destination = mkdtemp(prefix=dt.datetime.now().strftime("%Y%m%d-%H%M%S-"), dir=root)
    for record in records:
        shutil.move(record, destination)
    return f"已归档 {len(records)} 条待核验记录至 {destination}"


def run(settings: Settings, log: RunLog, *, dry_run: bool = False, force: bool = False) -> int:
    started = dt.datetime.now().astimezone()
    store = None
    notes = []

    def finish(status: str, detail: str = "") -> int:
        elapsed = (dt.datetime.now().astimezone() - started).total_seconds()
        row = [started.strftime("%Y-%m-%d %H:%M:%S"), "日常", status, round(max(0, elapsed) / 60, 1),
               "; ".join(filter(None, [*notes, detail]))]
        if dry_run:
            log.line(f"would add to {settings.runs_tab}: {row}")
        else:
            try:
                target = store or SheetStore.open(settings.sheet.id, settings.sheet.service_account_file)
                target.add_row(settings.runs_tab, row, sheet.RUNS_HEADER)
            except Exception as exc:
                log.line(f"could not write the Sheet row: {exc}")
            if status == "需检查":
                notify_review(settings.discord_webhook, log, game="白银之城", task="日常", started=row[0],
                              minutes=row[3], reason=detail.removeprefix("需检查："))
        return log.finish(status != "失败", detail or status)

    log.line(f"daily via ok-sp in {settings.oksp_path}")
    try:
        store = SheetStore.open(settings.sheet.id, settings.sheet.service_account_file)
        config = sheet.parse_config(store.rows(settings.config_tab))
    except Exception as exc:
        config = sheet.SheetConfig()
        notes.append(f"读取表格配置失败，使用默认配置: {exc}")
        log.line(notes[-1])
    changes, warning = config.training_changes()
    overlay = ConfigOverlay(settings.oksp_path / "configs", settings.root / "state" / "sp-overlay-backup", changes)
    if not dry_run:
        try:
            for name in overlay.restore():
                log.line(f"restored interrupted ok-sp config: {name}")
        except OSError as exc:
            return finish("失败", f"恢复 ok-sp 配置失败: {exc}")
    if not force and (not config.enabled or config.skip_once):
        if config.skip_once and not dry_run:
            try:
                store.set_value(settings.config_tab, sheet.SKIP_ONCE, "FALSE")
            except Exception as exc:
                notes.append(f"清除跳过一次标记失败: {exc}")
                log.line(notes[-1])
        return finish("跳过", sheet.SKIP_ONCE if config.skip_once else "日常任务已关闭")
    if not (settings.oksp_path / "main.py").is_file() or not settings.oksp_python.is_file():
        return finish("失败", "ok-sp or its Python was not found; check [sp] in settings.toml")
    if warning:
        notes.append(warning)
        log.line(warning)
    for line in overlay.preview():
        log.line(line)
    if dry_run:
        log.line(" ".join(oksp.command(settings.oksp_python)))
        return log.finish(True, "dry run, nothing was started or written")

    def screenshot() -> None:
        path = settings.root / "screenshots" / f"sp-daily-{dt.datetime.now():%Y%m%d-%H%M%S}.png"
        if save_screenshot(path):
            log.line(f"screenshot saved: {path}")

    try:
        outcome = oksp.run_task(settings, log.line, screenshot, overlay=overlay)
    except Exception as exc:
        return finish("失败", f"{type(exc).__name__}: {exc}")
    if outcome.error or not outcome.finished:
        return finish("失败", outcome.error or "ok-sp 未报告日常结果")
    if outcome.exit_code != 0:
        return finish("失败", f"ok-sp exited with code {outcome.exit_code}")
    if outcome.needs_review:
        notes.append(outcome.counts)
        if outcome.pending:
            try:
                log.line(archive_pending(settings))
            except OSError as exc:
                # Retrying the game cannot repair an archive failure.
                notes.append(f"待核验记录归档失败：{exc}")
                log.line(notes[-1])
        return finish("需检查", "需检查：" + (outcome.conclusion or "结果待核验"))
    return finish("成功", "一键日常完成")
