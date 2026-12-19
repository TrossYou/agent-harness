"""팀 레포에 push한 뒤, 열린 MR의 설명 · 답글을 코드에 맞추라고 세션에게 알린다.

PostToolUse 훅. Bash · PowerShell 명령에 `git ... push`가 있고 팀 레포(설정 team_repo.name)에서 돌았으면
additionalContext로 확인 목록을 넣는다. 막지 않는다(알림만).
리뷰 반영 뒤 MR 설명을 갱신하지 않으면 리뷰어가 「설명을 지금 코드에 맞춰 달라」고 되돌린다.

MR 머지 명령(glab mr merge · API 머지) 뒤에는 후 값 측정만 알린다(상시 측정, 설정 paths.measure_doc).
팀 레포인지는 작업 위치나 명령의 `-C` · `cd` · `-R` 대상으로 가린다. 명령 문자열 어디든 레포 이름이 있으면
걸면 운영 저장소 push의 커밋 메시지에 레포 이름이 들어 있어도 알림이 뜬다.
"""

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import harness_config as cfg  # noqa: E402

REMINDER = (
    "[MR 갱신 확인] 팀 레포에 push했다. push한 브랜치마다 열린 MR이 있으면 아래를 지금 한다.\n"
    "0. 묶음 rebase · 여러 브랜치 push면 그 MR 전부가 대상이다(하나만 고치고 넘어가지 않는다). "
    "각 MR 설명의 검증 커밋 해시가 지금 그 브랜치 맨 위와 같은지로 확인한다. "
    "설명이 낡으면 리뷰어가 승인을 미룬다\n"
    "1. MR 설명을 지금 코드에 맞춘다: 요약(바뀐 동작), 검증 줄의 커밋 해시 · 테스트 건수, 줄 수, "
    "앞 · 다음 MR 링크, 옮겨 가거나 빠진 내용. 리뷰로 바뀐 것은 요약에 한 줄씩\n"
    "2. 리뷰 반영이면 스레드마다 반영 커밋과 내용을 답글로 달고, 리뷰어에게 재리뷰를 요청한다\n"
    "3. 선행 MR이 머지된 뒤의 rebase면 range-diff로 내용이 같음을 확인해 답글로 남긴다\n"
    "4. 새 브랜치면 MR을 만든다(타겟은 쌓인 앞 브랜치, 리뷰어 지정)\n"
    "5. 착수 때 전 값을 잰 항목이면(보드 「열린 측정」 표) 머지 · 배포 뒤 같은 조건으로 후 값을 재 "
    "작업 기록 측정 절에 적고 그 행을 지운다"
)

MERGE_REMINDER = (
    "[후 값 측정] MR을 머지했다. 착수 때 전 값을 잰 항목이면(보드 배분 절 「열린 측정」 표, 작업 기록 측정 절) "
    "dev 배포가 끝난 뒤 같은 조건(데이터 · 계정 · 기기 · 3회 중앙값)으로 후 값을 재 작업 기록 측정 절에 적고, "
    "표에서 그 행을 지운다. 잴 것이 없던 티켓이면 넘어간다."
)

# 명령 자리(줄 처음 · ; · && · | · ( 뒤)의 git push 만. heredoc · 문자열 안의 글자는 무시
PUSH = re.compile(r"(?:^|[;&|(])\s*git(?:\s+-[Cc]\s+\S+)*\s+push\b", flags=re.MULTILINE)
MERGE = re.compile(r"\bglab\s+mr\s+merge\b|merge_requests/\d+/merge\b")


def main() -> None:
    try:
        sys.stdin.reconfigure(encoding="utf-8")
        data = json.load(sys.stdin)
    except ValueError:
        return
    if data.get("tool_name") not in ("Bash", "PowerShell"):
        return
    repo = str(cfg.get("team_repo.name") or "")
    if not repo:
        return
    repo_target = re.compile(r"(?:-C|\bcd|-R|--repo)\s+[\"']?[^\s\"';&|]*" + re.escape(repo))
    command = str((data.get("tool_input") or {}).get("command", ""))
    cwd = str(data.get("cwd", ""))
    if repo not in cwd and not repo_target.search(command):
        return
    if PUSH.search(command):
        context = REMINDER
    elif MERGE.search(command):
        context = MERGE_REMINDER
        if cfg.get("paths.measure_doc"):
            context += " 기준 · 틀은 %s 「상시 측정」" % cfg.rel("paths.measure_doc")
    else:
        return
    # Windows 기본 출력 인코딩(cp949)이면 한글이 깨지므로 UTF-8로 쓴다
    sys.stdout.reconfigure(encoding="utf-8")
    json.dump(
        {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": context}},
        sys.stdout,
        ensure_ascii=False,
    )


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
