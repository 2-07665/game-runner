"""Best-effort Discord alerts for final review verdicts."""

import json
import urllib.error
import urllib.request

from .runlog import RunLog


def notify_review(webhook: str, log: RunLog, *, game: str, task: str, started: str,
                  minutes: float, reason: str, account: str = "") -> None:
    if not webhook:
        log.line(f"Discord review notification skipped: no review_webhook for {game}")
        return
    title = " · ".join(filter(None, [game, account, task]))
    content = f"**需检查｜{title}**\n{started} 开始，耗时 {minutes} 分钟\n{reason or '请查看运行日志'}"
    payload = {"content": content[:1900], "allowed_mentions": {"parse": []}}
    try:
        request = urllib.request.Request(webhook, data=json.dumps(payload).encode("utf-8"),
                                         headers={"Content-Type": "application/json", "User-Agent": "game-runner"})
        with urllib.request.urlopen(request, timeout=5) as response:
            log.line(f"Discord review notification sent ({response.status})")
    except urllib.error.HTTPError as exc:
        log.line(f"Discord review notification failed (HTTP {exc.code})")
    except Exception as exc:
        # Exception messages can include the webhook token.
        log.line(f"Discord review notification failed ({type(exc).__name__})")
