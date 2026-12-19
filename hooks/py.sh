#!/bin/sh
# 훅용 Python 실행기. settings.json의 python 훅은 모두 이 스크립트를 거친다.
#
#   sh py.sh <훅.py> [인자...]
#
# Windows에는 `python`이 있고 Mac에는 `python3`만 있는 일이 흔하다. 훅 명령을 `python …`으로 적어 두면
# Mac에서는 명령을 못 찾아(exit 127) 규칙 주입 · 관문이 모두 조용히 빠진다.
# 그래서 python을 먼저 찾고 없으면 python3를 쓴다. 둘 다 없으면 훅을 건너뛴다.
#
# exec로 넘기므로 훅 입력(stdin) · 출력 · 종료 코드가 그대로 전달된다.

py=$(command -v python || command -v python3) || exit 0
exec "$py" "$@"
