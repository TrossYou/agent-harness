#!/usr/bin/env python3
"""이 세션이 이 프로젝트의 세션인지 가른다. 하네스 훅(관문 · 규칙 주입 · 상태 동기화 · 기록 검사)이 맨 앞에서 부른다.

한 운영 저장소에서 이 프로젝트 세션과 무관한 세션(다른 작업 · 메모 등)이 같은 폴더에서 돈다.
작업 위치로는 가를 수 없어서 세션 자체의 표시를 본다. 둘 중 하나면 이 프로젝트 세션이다.
  1. 세션 제목에 설정 sessions.tags 의 태그(예 [배분] · [감시] · [리뷰] · [기능 영역] · [인프라])
  2. 첫 사용자 메시지에 설정 project.keyword(첫 멘트 틀은 모두 「<keyword> … 세션이야」로 시작한다)
     또는 첫 입력이 설정 sessions.commands 의 커맨드(/출근 · /퇴근)
제목은 첫 응답 뒤에야 붙으므로 2번이 그 사이를 메운다.

훅 입력의 session_id · session_title · transcript_path · prompt만 쓰므로 Windows · Mac에서 똑같이 돈다.
한 번 판정되면 설정 state.session_markers 폴더에 표시를 남기고 다시 읽지 않는다.
하위 에이전트의 도구 호출도 부모 세션의 session_id로 들어오므로 같은 판정을 받는다.

명령줄로 부르면(셸 훅용) stdin의 훅 입력을 읽어 이 프로젝트 세션이면 0, 아니면 1로 끝난다.
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness_config as cfg  # noqa: E402

HEAD_LINES = 300            # 첫 사용자 메시지는 기록 앞쪽 몇 줄 안에 있다
TAIL_BYTES = 2 * 1024 * 1024  # 제목(custom-title)은 기록에 수십 줄마다 다시 남는다
TITLE_LINE = re.compile(r'"type"\s*:\s*"custom-title".*?"customTitle"\s*:\s*"((?:[^"\\]|\\.)*)"')


def state_dir() -> Path:
    # 시험할 때는 HARNESS_SESSION_STATE_DIR로 표시 폴더를 바꿔 실제 표시를 건드리지 않는다
    return Path(os.environ.get("HARNESS_SESSION_STATE_DIR") or cfg.state_file("session_markers"))


def _title_tag() -> re.Pattern:
    tags = "|".join(re.escape(t) for t in cfg.get("sessions.tags", []))
    return re.compile(r"\[(%s)\]" % tags) if tags else re.compile(r"(?!)")


def _command() -> re.Pattern:
    # 입력 그대로(prompt) 또는 기록에 남는 <command-name>/출근</command-name> 꼴 둘 다 잡는다
    cmds = "|".join(re.escape(c) for c in cfg.get("sessions.commands", []))
    return re.compile(r"(?:^|<command-name>)/(%s)(?:\s|<|$)" % cmds) if cmds else re.compile(r"(?!)")


def _marker(session_id: str) -> Path:
    return state_dir() / re.sub(r"[^\w.-]", "_", session_id)


def _text_of(entry: dict) -> str:
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(
            block.get("text", "") for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        )
    return ""


def _first_user_text(transcript: Path) -> str | None:
    with transcript.open(encoding="utf-8", errors="replace") as fh:
        for i, line in enumerate(fh):
            if i >= HEAD_LINES:
                break
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if entry.get("type") != "user" or entry.get("isMeta"):
                continue
            text = _text_of(entry).strip()
            # /clear 기록과 로컬 명령 출력은 사용자가 한 말이 아니다
            if text and not text.startswith(("<local-command", "<command-name>/clear")):
                return text
    return None


def _last_title(transcript: Path) -> str:
    size = transcript.stat().st_size
    with transcript.open("rb") as fh:
        fh.seek(max(0, size - TAIL_BYTES))
        tail = fh.read().decode("utf-8", errors="replace")
    titles = TITLE_LINE.findall(tail)
    if not titles:
        return ""
    try:
        return json.loads(f'"{titles[-1]}"')
    except ValueError:
        return titles[-1]


def _says_project(text: str) -> bool:
    keyword = str(cfg.get("project.keyword") or "")
    return (bool(keyword) and keyword in text) or bool(_command().search(text.strip()))


def classify(payload: dict) -> bool | None:
    """이 프로젝트 세션이면 True, 아니면 False, 판정하다 실패하면 None."""
    try:
        session_id = str(payload.get("session_id") or "")
        if session_id and _marker(session_id).exists():
            return True

        title_tag = _title_tag()
        hit = bool(title_tag.search(str(payload.get("session_title") or "")))
        transcript = Path(str(payload.get("transcript_path") or ""))
        if not hit and transcript.is_file():
            first = _first_user_text(transcript)
            if first is None:
                # 아직 기록에 사용자 메시지가 없다 = 첫 메시지를 보내는 중(UserPromptSubmit)
                first = str(payload.get("prompt") or "")
            hit = _says_project(first) or bool(title_tag.search(_last_title(transcript)))
        elif not hit:
            hit = _says_project(str(payload.get("prompt") or ""))

        if hit and session_id:
            state_dir().mkdir(parents=True, exist_ok=True)
            _marker(session_id).touch()
        return hit
    except Exception:
        return None


def is_project(payload: dict) -> bool:
    """판정에 실패하면 이 프로젝트 세션으로 본다. 관문이 빠지는 쪽보다 한 번 더 묻는 쪽이 낫다."""
    return classify(payload) is not False


def read_payload() -> dict:
    """훅 입력은 UTF-8이다. Windows 기본 입력 인코딩(cp949)으로 읽으면 한글 제목 · 첫 메시지가 깨진다."""
    sys.stdin.reconfigure(encoding="utf-8")
    data = json.load(sys.stdin)
    return data if isinstance(data, dict) else {}


if __name__ == "__main__":
    try:
        data = read_payload()
    except ValueError:
        sys.exit(1)
    # 셸 훅(상태 push)은 판정에 실패하면 돌지 않는 쪽이 안전하다
    sys.exit(0 if classify(data) is True else 1)
