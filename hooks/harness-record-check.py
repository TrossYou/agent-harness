#!/usr/bin/env python3
"""작업 기록에 측정 절이 있는지 본다. PostToolUse(Write · Edit · MultiEdit) 훅.

<설정 paths.raw_dir>/YYMMDD-작업-*.md 를 쓰거나 고친 뒤, 「측정」 제목 절(또는 「측정:」 줄)이 없거나
내용이 비었으면 additionalContext로 경고한다. 설정 record.pass_words(「잴 것 없음」 「못 잼」)도 통과다. 막지 않는다.
설정 record.since(YYMMDD) 이후 날짜의 기록만 본다. 그 전 기록은 이 규칙이 생기기 전에 쓴 것이라
덧붙일 때마다 경고하지 않는다. 새 프로젝트는 0으로 두면 모든 작업 기록을 본다.
이 프로젝트 세션(harness_session.py 판정)에서만 돈다.

상시 측정의 「기록」 장치다. 「전」 값은 바꾸기 전에만 잴 수 있어 이 훅이 잡지 못하므로, 착수 · 발견 때는
첫 멘트 · 규칙이 맡는다.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness_config as cfg  # noqa: E402
import harness_session  # noqa: E402

HEADING = re.compile(r"^(#{1,6})\s*.*측정")
LINE = re.compile(r"^\s*측정\s*[:：]\s*(.*)$")
PLACEHOLDER = re.compile(r"<[^>]*>")

WARN = (
    "[측정 절 확인] 방금 쓴 작업 기록 `{name}`에 {what}. 상시 측정 규칙(규칙 정본 「기록」 장)상 작업 기록에는 측정 절이 있어야 한다. "
    "잰 것이 있으면 `## 측정` 아래에 무엇 · 왜 · 전 · 후(값 · 날짜 · 조건 · 출처) · 잰 사람 / 바꾼 사람 / 내 몫 · 비교의 한계를, "
    "없으면 「잴 것 없음」, 재야 했는데 못 쟀으면 「못 잼 — 이유」를 적는다. 값을 지어내지 않는다."
)


def record_pattern() -> re.Pattern:
    raw = [re.escape(p) for p in cfg.rel("paths.raw_dir").strip("/").split("/") if p]
    return re.compile(r"[\\/]" + r"[\\/]".join(raw) + r"[\\/](\d{6})-작업-[^\\/]*\.md$")


def measure_body(text: str) -> str | None:
    """측정 절의 내용. 절이 없으면 None."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        head = HEADING.match(line)
        inline = LINE.match(line)
        if not head and not inline:
            continue
        body = [inline.group(1)] if inline else []
        level = len(head.group(1)) if head else 7
        for nxt in lines[i + 1:]:
            m = re.match(r"^(#{1,6})\s", nxt)
            if m and len(m.group(1)) <= level:
                break
            body.append(nxt)
        return "\n".join(body)
    return None


def has_values(body: str) -> bool:
    """틀의 「- 전: <값>」처럼 이름표와 빈칸만 있으면 False. 이름표(첫 콜론 앞)는 내용으로 치지 않는다."""
    for line in body.splitlines():
        line = PLACEHOLDER.sub("", line).strip().lstrip("-*").strip()
        if re.match(r"^[^:：]{1,20}[:：]", line):
            line = re.split(r"[:：]", line, maxsplit=1)[1]
        if re.sub(r"[\s\-*·/|`()]", "", line):
            return True
    return False


def main() -> None:
    try:
        payload = harness_session.read_payload()
    except ValueError:
        return
    tool_input = payload.get("tool_input") or {}
    path = str(tool_input.get("file_path") or "")
    m = record_pattern().search(path)
    if not m or int(m.group(1)) < int(cfg.get("record.since", 0)):
        return
    if harness_session.classify(payload) is not True:
        return
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return
    body = measure_body(text)
    if body is not None:
        if any(w in body for w in cfg.get("record.pass_words", ["잴 것 없음", "못 잼"])):
            return
        if has_values(body):
            return
    what = "측정 절이 없다" if body is None else "측정 절이 비어 있다(틀의 빈칸만 있음)"
    warn = WARN.format(name=Path(path).name, what=what)
    if cfg.get("paths.measure_doc"):
        warn += " 틀: %s 「상시 측정」" % cfg.rel("paths.measure_doc")
    sys.stdout.reconfigure(encoding="utf-8")
    json.dump({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": warn}},
              sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
