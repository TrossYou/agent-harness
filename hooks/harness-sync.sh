#!/bin/sh
# 하네스 상태 파일을 기기 사이에 넘긴다. 응답이 끝날 때(Stop 훅) 도는 상태 push다.
#
#   sh harness-sync.sh push    설정 sync.push_paths의 변경분만 커밋하고 민다
#
# 이 프로젝트 세션(harness_session.py 판정)에서만 돈다. 운영 저장소의 다른 세션 응답 끝에서는 커밋하지 않는다.
# 당기기는 harness-context.py가 세션 시작과 첫 메시지 때 한다.
#
# SessionEnd가 아니라 Stop인 이유: 데스크톱 앱 세션은 며칠씩 열려 있고, 노트북을 덮으면
# SessionEnd가 오지 않는다. Stop은 응답마다 오므로 마지막 응답까지는 항상 넘어가 있다.
# 변경이 없으면 git status 한 번으로 끝난다. LLM을 부르지 않으므로 토큰은 들지 않는다.
# 판단이 들어간 인수인계(무엇을 왜 했나)는 훅이 쓰지 못하므로 /퇴근 커맨드가 맡는다.
#
# 설정
#   sync.push_paths  커밋할 경로(운영 저장소 루트 기준, 공백 없이)
#   sync.branch      이 브랜치 체크아웃에서만 돈다(기본 main). 워크트리에서는 돌지 않는다
#   sync.log_file    (선택) 변경 기록 파일. 있으면 하루에 기기당 한 줄을 덧붙이고 함께 커밋한다.
#                    그 파일에 사람이 고친 미커밋 수정이 있으면 섞이지 않게 자동 커밋을 건너뛴다
#
# 문제가 없으면 아무것도 출력하지 않는다. 실패해도 세션을 막지 않는다(항상 exit 0).

mode="$1"
hooks=$(cd "$(dirname "$0")" && pwd)
py=$(command -v python || command -v python3) || exit 0

# 이 프로젝트 세션이 아니면 아무것도 하지 않는다. 판정은 훅 입력(stdin)을 읽는다
"$py" "$hooks/harness_session.py" || exit 0

git rev-parse --git-dir >/dev/null 2>&1 || exit 0
root=$(git rev-parse --show-toplevel 2>/dev/null) || exit 0
# 줄 끝 \r은 Windows Python 출력에 섞일 수 있어 지운다(남으면 경로가 달라져 git add가 헛돈다)
name=$("$py" "$hooks/harness_config.py" get project.name 2>/dev/null | tr -d '\r') || exit 0
paths=$("$py" "$hooks/harness_config.py" sync-paths 2>/dev/null | tr -d '\r') || exit 0
branch=$("$py" "$hooks/harness_config.py" get sync.branch 2>/dev/null | tr -d '\r')
logf=$("$py" "$hooks/harness_config.py" get sync.log_file 2>/dev/null | tr -d '\r')
[ -z "$branch" ] || [ "$branch" = "None" ] && branch=main
[ "$logf" = "None" ] && logf=""
[ -z "$paths" ] && exit 0
first=$(printf '%s\n' "$paths" | head -n 1)
[ -d "$root/$first" ] || exit 0

# 워크트리와 정한 브랜치 밖에서는 아무것도 하지 않는다.
# Git Bash에서는 두 경로의 표기가 달라(/c/… 와 C:/…) 그대로 비교하면 늘 다르다고 나온다. cd로 정규화한다.
gitdir=$(git rev-parse --absolute-git-dir 2>/dev/null)
common=$(git rev-parse --git-common-dir 2>/dev/null)
[ -n "$gitdir" ] && gitdir=$(cd "$gitdir" 2>/dev/null && pwd)
[ -n "$common" ] && common=$(cd "$common" 2>/dev/null && pwd)
[ "$gitdir" != "$common" ] && exit 0
[ "$(git rev-parse --abbrev-ref HEAD 2>/dev/null)" = "$branch" ] || exit 0

cd "$root" || exit 0

if [ "$mode" = "push" ]; then
  # 경로에 공백이 없다고 본다(설정 sync.push_paths). 줄마다 하나씩 단어로 나눈다
  set -f
  set -- $paths
  set +f
  changed=$(git status --porcelain -- "$@" 2>/dev/null)
  [ -z "$changed" ] && exit 0

  logs=""
  if [ -n "$logf" ] && [ -f "$logf" ]; then
    # 변경 기록 파일에 사람의 미커밋 수정이 있으면 함께 커밋될 수 있어 자동 커밋을 건너뛴다
    if [ -n "$(git status --porcelain -- "$logf" 2>/dev/null)" ]; then
      printf '%s 동기화 — %s에 커밋 안 된 수정이 있어 자동 커밋을 건너뛰었다. /퇴근으로 정리할 것.\n' "$name" "$logf"
      exit 0
    fi
    today=$(date +%Y-%m-%d)
    host=$(hostname 2>/dev/null || echo unknown)
    # 응답마다 적으면 기록이 덮이므로 하루에 기기당 한 줄만 남긴다
    head="## [$today] 하네스 동기화 — $name 상태 파일(자동, $host)"
    if ! grep -qF "$head" "$logf"; then
      files=$(printf '`%s/`, ' "$@")
      printf '\n%s\n- 이 기기에서 원격으로. Stop 훅이 응답마다 변경분을 커밋한다. 이날의 상세는 `git log -- %s`로 본다.\n- 대상: %s\n' \
        "$head" "$*" "${files%, }" >> "$logf"
    fi
    logs="$logf"
  fi

  host=$(hostname 2>/dev/null || echo unknown)
  git add -- "$@" $logs 2>/dev/null
  # 추적 중인 파일이 하나도 없는 경로를 commit 경로로 주면 「pathspec did not match」로 커밋 전체가 실패한다
  # (새 프로젝트 첫날 기록 폴더가 비어 있을 때). 그런 경로는 뺀다
  known=""
  for p in "$@"; do
    [ -n "$(git ls-files -- "$p" | head -n 1)" ] && known="$known $p"
  done
  [ -z "$known" ] && exit 0
  git commit -q -m "harness: $name 상태 자동 동기화 ($host)" -- $known $logs 2>/dev/null || exit 0
  git push -q 2>/dev/null || printf '%s 동기화 — 커밋은 했지만 push에 실패했다. 다음 세션에서 `git push` 할 것.\n' "$name"
  exit 0
fi

exit 0
