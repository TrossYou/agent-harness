#!/usr/bin/env python3
"""최종 관문 앞에서 멈추는 PreToolUse 훅 (규칙 정본 「최종 관문」 장).

사람 승인 없이 넘지 않는 관문은 넷이다.
  1. MR/PR 생성과 머지   2. 파일·브랜치 삭제, force push   3. 배포와 외부 공개   4. 의존성 추가
프롬프트에 적어 두는 것만으로는 모델이나 도구가 바뀌면 사라지므로, 통로(도구 호출)에서 건다.
막는 것이 아니라 묻는다(permissionDecision = ask). 사람이 허락하면 그대로 진행된다.

되돌리기 어려운 것만 건다. 일반 git push · MR 설명 수정 · 답글 · Jira 상태 전환처럼 되돌릴 수 있고 자주 하는 일은
걸지 않는다. 단계마다 묻게 하면 그것이 병목이 된다.

검사 대상
  - Bash · PowerShell: 명령 문자열
  - Edit · Write · NotebookEdit: 파일 경로 (팀 레포 안에서 설정 team_repo.my_dirs 밖을 고치려 하면 묻는다 — 레포 경계.
    my_dirs 가 비어 있으면 이 검사는 하지 않는다)
  - mcp__…: 설정 gate.mcp_write 에 맞는 생성 · 삭제 도구(Jira · Confluence · Notion 등)

프로젝트마다 다른 것은 설정에 둔다.
  gate.deploy_tools       배포 도구(예 vercel). 실행되는 자리에 있을 때만 묻고 read_only 하위 명령은 넘긴다
  gate.extra_shell_rules  [정규식, 관문 번호, 설명] 목록(예 운영 DB 변경, 이슈 생성 스크립트, 다른 언어의 패키지 관리자)
  gate.build_dirs         지워도 묻지 않을 빌드 산출물 폴더 이름(없으면 .next · coverage)
아래 SHELL_RULES는 Git · npm 계열 · pip처럼 어느 프로젝트에나 있는 것만 담는다.

입력을 못 읽거나 예외가 나면 아무것도 하지 않는다(exit 0). 관문은 멈추게 하는 장치이지 세션을 깨는 장치가 아니다.
패턴을 더하거나 빼면 규칙 정본 「최종 관문」 장도 같이 고친다.

이 프로젝트 세션(harness_session.py 판정)에서만 건다. 운영 저장소의 다른 세션은 건너뛴다.
다만 명령 · 경로 · 작업 위치에 팀 레포 이름이 보이면 어떤 세션이든 건다. 판정에 실패하면 이 프로젝트 세션으로 본다.
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness_config as cfg  # noqa: E402
import harness_session  # noqa: E402

SHELL_TOOLS = {"Bash", "PowerShell"}
FILE_TOOLS = {"Edit", "Write", "NotebookEdit"}

# (정규식, 관문 번호, 설명). 명령 문자열 전체에 대해 search 한다.
SHELL_RULES = [
    # 1. MR/PR 생성과 머지 (설명 수정 · 답글은 걸지 않는다)
    (re.compile(r"\bgh\s+pr\s+(create|merge|close)\b"), "관문 1", "GitHub PR 생성·머지"),
    (re.compile(r"\bglab\s+mr\s+(create|merge|close|reopen)\b"), "관문 1", "GitLab MR 생성·머지"),
    (re.compile(r"merge_request\.(create|auto_merge|merge_when_pipeline_succeeds)"), "관문 1", "push 옵션으로 MR 생성·자동 머지"),
    (re.compile(r"merge_requests/\d+/merge\b"), "관문 1", "API 로 MR 머지"),
    # 2. 삭제와 force push (일반 push 는 걸지 않는다)
    (re.compile(r"\bgit\s+push\b.*(\s--force\b|\s-f\b|\s--force-with-lease\b|\s\+\S+:)"), "관문 2", "force push"),
    (re.compile(r"\bgit\s+push\b.*(--delete\b|\s:\S+)"), "관문 2", "원격 브랜치 삭제"),
    (re.compile(r"\bgit\s+branch\s+(-D|-d|--delete)\b"), "관문 2", "로컬 브랜치 삭제"),
    (re.compile(r"\bgit\s+(rm|clean|stash\s+(drop|clear))\b"), "관문 2", "git 으로 파일·작업 삭제"),
    (re.compile(r"\bgit\s+(reset\s+--hard|checkout\s+--\s|restore\s)"), "관문 2", "작업 내용 되돌리기(복구 불가)"),
    (re.compile(r"(^|[;&|]\s*)(rm|rmdir|unlink)\s"), "관문 2", "파일·폴더 삭제"),
    (re.compile(r"\b(Remove-Item|rmdir|rd|del|erase)\b", re.IGNORECASE), "관문 2", "PowerShell 파일·폴더 삭제"),
    # 3. 배포와 외부 공개 — 설정 gate.deploy_tools · gate.extra_shell_rules 에서 더한다(아래 shell_rules)
    # 4. 의존성 추가
    (re.compile(r"\b(npm|pnpm|yarn|bun)\s+(install|i|add|uninstall|remove|rm|un|update|up|link)\b"), "관문 4", "패키지 설치·제거"),
    (re.compile(r"\b(npx|pnpm\s+dlx|bunx)\s+(create-[\w@/.-]+|shadcn[@\w.]*\s+(init|add)|@sentry/wizard|storybook[@\w.]*\s+init)"), "관문 4", "생성기 실행(의존성이 들어온다)"),
    (re.compile(r"\bpip3?\s+install\b"), "관문 4", "Python 패키지 설치"),
    # 다른 언어의 패키지 관리자(gradle · cargo · go get 등)는 설정 gate.extra_shell_rules 에 「관문 4」로 더한다
]

DELETE_WHATS = ("파일·폴더 삭제", "PowerShell 파일·폴더 삭제")


def deploy_rule(tool: dict):
    """배포 도구가 실행되는 자리(명령 맨 앞 · ; & | ( 줄바꿈 뒤 · npx · pnpm dlx · bunx 뒤)일 때만 잡는다.
    낱말만 보면 grep · 설정 파일 읽기 · 커밋 메시지 같은 읽기 · 문서 작업까지 묻게 된다."""
    name = re.escape(tool["tool"])
    skip = "|".join(re.escape(s) for s in tool.get("read_only", []))
    tail = r"(?!\s+(%s)\b)" % skip if skip else ""
    return (re.compile(r"(^\s*|[;&|(\n]\s*|\b(npx|pnpm\s+dlx|bunx)\s+)%s(?=\s|$)%s" % (name, tail)),
            "관문 3", tool.get("what") or (tool["tool"] + " 배포"))


def shell_rules() -> list:
    rules = list(SHELL_RULES)
    at = next(i for i, r in enumerate(rules) if r[1] == "관문 4")
    extra = [deploy_rule(t) for t in cfg.get("gate.deploy_tools", [])]
    extra += [(re.compile(p), gate, what) for p, gate, what in cfg.get("gate.extra_shell_rules", [])]
    return rules[:at] + extra + rules[at:]


def ask(reason: str) -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": reason,
        }
    }, ensure_ascii=False))
    sys.exit(0)


# 테스트 · 검사 중에 만들고 지우는 임시 파일은 묻지 않는다.
# 예외 대상: 세션 scratchpad(…/AppData/Local/Temp/claude/…, $S), /tmp, *.tsbuildinfo,
# 설정 gate.build_dirs 의 빌드 산출물 폴더(없으면 .next · coverage).
# 삭제 명령의 대상이 모두 예외 대상일 때만 넘긴다. 하나라도 밖이면 평소대로 묻는다.
SCRATCH_BASE = r"temp[\\/]+claude[\\/]|^\$S([\\/]|$)|^\"?\$S[\\/\"]|^/tmp/|\.tsbuildinfo$"


def scratch() -> re.Pattern:
    dirs = cfg.get("gate.build_dirs", [".next", "coverage"]) or []
    extra = "".join(r"|(^|[\\/])%s([\\/]|$)" % re.escape(d) for d in dirs if d)
    return re.compile(r"(?i)(%s%s)" % (SCRATCH_BASE, extra))


DELETE_CMD = re.compile(r"(?i)^(rm|rmdir|unlink|remove-item|rd|del|erase)$")


def delete_targets_all_scratch(command: str) -> bool:
    found = False
    for segment in re.split(r"[;&|]+|\n", command):
        words = segment.strip().split()
        if not words or not DELETE_CMD.match(words[0]):
            continue
        targets = [w.strip("'\"") for w in words[1:] if not w.startswith("-")]
        if not targets or not all(scratch().search(t) for t in targets):
            return False
        found = True
    return found


def check_shell(command: str) -> None:
    hits = []
    for pattern, gate, what in shell_rules():
        if pattern.search(command):
            if what in DELETE_WHATS and delete_targets_all_scratch(command):
                continue
            hits.append(f"{gate}: {what}")
    if hits:
        ask("최종 관문(%s 규칙 「최종 관문」)이라 사람 승인이 필요하다 — " % cfg.get("project.name")
            + " / ".join(dict.fromkeys(hits)))


def check_file(tool_input: dict) -> None:
    repo = str(cfg.get("team_repo.name") or "")
    mine = [d for d in cfg.get("team_repo.my_dirs", []) if d]
    if not repo or not mine:
        return
    allowed = "|".join(re.escape(d) for d in mine)
    team_repo = re.compile(r"%s[\\/](?!(%s)[\\/])(\S*)" % (re.escape(repo), allowed))
    path = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
    m = team_repo.search(path)
    if m and m.group(2):
        ask(f"팀 레포에서 내 영역({' · '.join(d + '/' for d in mine)}) 밖을 고치려 한다(레포 경계): `{path}`. "
            "다른 폴더는 각 담당 몫이다")


def main() -> None:
    try:
        payload = harness_session.read_payload()
    except (json.JSONDecodeError, ValueError):
        sys.exit(0)
    try:
        tool = payload.get("tool_name") or ""
        tool_input = payload.get("tool_input") or {}
        repo = str(cfg.get("team_repo.name") or "")
        team_repo = bool(repo) and repo in json.dumps(tool_input, ensure_ascii=False) + str(payload.get("cwd") or "")
        if not team_repo and not harness_session.is_project(payload):
            sys.exit(0)
        if tool in SHELL_TOOLS:
            check_shell(tool_input.get("command") or "")
        elif tool in FILE_TOOLS:
            check_file(tool_input)
        elif tool.startswith("mcp__") and cfg.get("gate.mcp_write") and re.search(cfg.get("gate.mcp_write"), tool):
            ask("이슈 · 문서 생성·삭제는 팀에 보이는 일이라(관문 3) 사람 승인이 필요하다: " + tool.split("__")[-1])
    except Exception:
        pass
    sys.exit(0)


if __name__ == "__main__":
    main()
