#!/usr/bin/env python3
"""세션 운영 하네스의 설정(harness.config.json)을 읽는다. 훅과 순회 스크립트가 함께 쓴다.

설정은 운영 저장소(이 하네스를 까는 저장소, 팀 레포와 따로 둔다) 루트의 `.claude/harness.config.json` 하나다.
찾는 순서는 다음과 같다.
  1. 환경 변수 HARNESS_CONFIG 에 적힌 경로(시험할 때 상태 파일을 바꾼 사본을 쓰려고 둔다)
  2. 이 파일이 있는 곳에서 위로 올라가며 `.claude/harness.config.json`
  3. 작업 위치(cwd)에서 위로 올라가며 같은 파일

운영 저장소 루트는 설정 파일이 든 `.claude` 의 부모다. 설정에 `root` 가 있으면 그것을 쓴다(사본을 다른 곳에 둘 때).
설정 안의 상대 경로는 모두 운영 저장소 루트 기준이고, `~` 는 홈으로 푼다.

명령줄로 부르면 셸 훅(harness-sync.sh)이 쓸 값을 한 줄에 하나씩 낸다.
    python harness_config.py sync-paths     상태 push 대상 경로
    python harness_config.py get <점 경로>   값 하나(예: project.name)
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

NAME = "harness.config.json"


def _find() -> Path | None:
    env = os.environ.get("HARNESS_CONFIG")
    if env:
        return Path(env).expanduser()
    for start in (Path(__file__).resolve().parent, Path.cwd().resolve()):
        for d in (start, *start.parents):
            p = d / ".claude" / NAME
            if p.is_file():
                return p
            if d.name == ".claude" and (d / NAME).is_file():
                return d / NAME
    return None


_cache: dict | None = None


def load() -> dict:
    """설정 전체. 못 찾으면 FileNotFoundError."""
    global _cache
    if _cache is None:
        path = _find()
        if path is None or not path.is_file():
            raise FileNotFoundError(f"{NAME} 을 찾지 못했다 — 운영 저장소 루트 .claude/ 에 두거나 HARNESS_CONFIG 에 경로를 넣어라")
        cfg = json.loads(path.read_text(encoding="utf-8"))
        cfg["_path"] = str(path)
        cfg["_root"] = str(Path(cfg.get("root") or path.resolve().parent.parent).expanduser())
        _cache = cfg
    return _cache


def get(dotted: str, default=None):
    node = load()
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return default
        node = node[part]
    return node


def root() -> Path:
    return Path(load()["_root"])


def path(dotted: str) -> Path:
    """설정의 경로 값을 절대 경로로. 상대 경로는 운영 저장소 루트 기준."""
    value = str(get(dotted) or "")
    p = Path(os.path.expanduser(value))
    return p if p.is_absolute() else root() / p


def rel(dotted: str) -> str:
    """설정의 경로 값을 적힌 그대로(문서 · 안내문에 넣을 때)."""
    return str(get(dotted) or "").replace("\\", "/")


def state_file(name: str) -> str:
    """상태 파일 경로. 시험할 때는 설정 사본에서 이 값만 바꾼다."""
    return os.path.expanduser(str(get("state." + name)))


def mr_url() -> str:
    return "https://%s/%s/-/merge_requests/%%d" % (get("gitlab.host"), get("gitlab.project_path"))


def jira_url() -> str:
    return "%s/browse/%%s" % str(get("jira.site")).rstrip("/")


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        # Windows에서는 print가 줄 끝을 \r\n으로 내고, 셸이 그 \r을 경로 · 이름에 붙여 git add가 헛돈다(2026-11-03 시험에서 확인)
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    try:
        if sys.argv[1:2] == ["sync-paths"]:
            print("\n".join(str(p).replace("\\", "/") for p in get("sync.push_paths", [])))
        elif sys.argv[1:2] == ["get"] and len(sys.argv) > 2:
            value = get(sys.argv[2])
            print(value if not isinstance(value, (dict, list)) else json.dumps(value, ensure_ascii=False))
        else:
            print(__doc__)
            sys.exit(1)
    except FileNotFoundError as e:
        print(e, file=sys.stderr)
        sys.exit(1)
