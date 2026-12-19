#!/usr/bin/env python3
"""이 프로젝트 세션에만 규칙 정본을 넣고 운영 저장소를 당긴다. SessionStart · UserPromptSubmit 훅.

  python harness-context.py <조각 번호>   1 · 2 · 3 중 하나. 조각마다 따로 등록한다

규칙을 ~/.claude/rules/로 복사해 두면 운영 저장소의 모든 세션(이 프로젝트와 무관한 세션까지)이 불러온다.
그래서 harness_session.py가 이 프로젝트 세션이라고 판정한 세션에만 훅 컨텍스트로 넣는다.
정본은 설정 paths.rules 한 파일이고 사본을 두지 않는다.

훅 컨텍스트는 문자열 하나에 1만 자가 상한이고, 넘으면 앞 2천 자만 보인다. 그래서 정본을
「##」 장 단위로 설정 context.chunk(기본 9천) 자 안쪽 조각으로 나누고, 조각마다 훅을 하나씩 등록해 각자 한 조각을 넣는다.
조각 수(설정 context.parts)보다 규칙이 길어지면 마지막 조각에 정본을 Read로 읽으라는 안내를 붙인다.

언제 넣나
  - SessionStart: resume · compact · clear · fork처럼 기록이 있어 판정할 수 있을 때. 압축 뒤 규칙이 빠지지 않게
    매번 넣는다. startup은 아직 첫 메시지가 없어 제목(--name)이 있을 때만 판정된다
  - UserPromptSubmit: 판정됐는데 이 세션에 아직 넣지 않았을 때(첫 메시지가 대개 이때다)
당기기는 1번 조각이 넣을 때만, 설정 sync.branch(기본 main) 체크아웃에서만 한다. 시험할 때는 HARNESS_NO_PULL=1로 끈다.

판정 · 주입에 실패해도 세션을 막지 않는다(항상 exit 0).
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness_config as cfg  # noqa: E402
import harness_session  # noqa: E402


def split_rules(text: str, chunk: int) -> list[str]:
    sections, current = [], []
    for line in text.splitlines(keepends=True):
        if line.startswith("## ") and current:
            sections.append("".join(current))
            current = []
        current.append(line)
    if current:
        sections.append("".join(current))

    chunks, buf = [], ""
    for section in sections:
        while len(section) > chunk:  # 한 장이 조각보다 길면 줄 단위로 자른다
            cut = section.rfind("\n", 0, chunk) + 1 or chunk
            if buf:
                chunks.append(buf)
                buf = ""
            chunks.append(section[:cut])
            section = section[cut:]
        if len(buf) + len(section) > chunk and buf:
            chunks.append(buf)
            buf = ""
        buf += section
    if buf:
        chunks.append(buf)
    return chunks


def pull() -> str:
    """설정 sync.branch(기본 main) 체크아웃에서만 당긴다. 워크트리 · 다른 브랜치면 건너뛴다(harness-sync.sh와 같은 조건)."""
    if os.environ.get("HARNESS_NO_PULL"):
        return ""
    root = cfg.root()

    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                              text=True, encoding="utf-8", timeout=25).stdout.strip()
    try:
        gitdir = Path(git("rev-parse", "--absolute-git-dir")).resolve()
        common = (root / git("rev-parse", "--git-common-dir")).resolve()
        if gitdir != common or git("rev-parse", "--abbrev-ref", "HEAD") != (cfg.get("sync.branch") or "main"):
            return ""
        done = subprocess.run(["git", "-C", str(root), "pull", "--ff-only", "-q"],
                              capture_output=True, timeout=25)
        if done.returncode != 0:
            return "%s 동기화 — 운영 저장소를 당기지 못했다(갈라졌거나 오프라인). `git status`로 확인할 것.\n\n" % cfg.get("project.name")
    except Exception:
        return ""
    return ""


def main() -> None:
    part = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 1
    try:
        payload = harness_session.read_payload()
    except ValueError:
        return
    event = payload.get("hook_event_name") or ""
    session_id = str(payload.get("session_id") or "")
    if harness_session.classify(payload) is not True:
        return

    done_marker = harness_session.state_dir() / f"{harness_session._marker(session_id).name}.rules{part}"
    if event == "UserPromptSubmit" and done_marker.exists():
        return

    parts = int(cfg.get("context.parts", 3))
    rules_rel = cfg.rel("paths.rules")
    note = pull() if part == 1 else ""
    chunks = split_rules(cfg.path("paths.rules").read_text(encoding="utf-8"), int(cfg.get("context.chunk", 9000)))
    if part > len(chunks):
        body = ""
    else:
        body = chunks[part - 1]
        if part == parts and len(chunks) > parts:
            body += f"\n\n(규칙이 길어 {parts + 1}번째 조각부터 빠졌다. `{rules_rel}`를 Read로 끝까지 읽고 따를 것)\n"
    if body:
        name = cfg.get("project.name")
        head = (f"[{name} 세션 규칙 {part}/{min(len(chunks), parts)}] 이 세션은 {name} 세션으로 판정돼 "
                f"규칙 정본 `{rules_rel}`을 훅이 넣는다. 아래는 그 내용이고 사용자 지시와 같은 무게로 따른다.\n\n")
        context = note + head + body
        sys.stdout.reconfigure(encoding="utf-8")
        json.dump({"hookSpecificOutput": {"hookEventName": event or "SessionStart",
                                          "additionalContext": context}},
                  sys.stdout, ensure_ascii=False)
    if session_id:
        done_marker.parent.mkdir(parents=True, exist_ok=True)
        done_marker.touch()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
