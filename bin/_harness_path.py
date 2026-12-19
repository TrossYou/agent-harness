"""순회 스크립트가 설정 로더(harness_config.py)를 찾게 한다. import 하기만 하면 된다.

로더는 훅 폴더(운영 저장소 루트 .claude/hooks/)에 하나만 둔다. 스크립트는 harness/<프로젝트>/bin/ 에 있으므로
찾는 순서는 이 폴더 → 옆의 ../hooks/(템플릿 폴더에서 그대로 돌릴 때) → 위로 올라가며 .claude/hooks/ 다.

명령줄에 `--config <경로>`가 있으면 그 설정을 쓴다(환경 변수 HARNESS_CONFIG와 같다). 시험할 때 상태 파일만 바꾼
설정 사본을 넘기는 데 쓴다. 이 인자는 여기서 빼므로 스크립트 본문은 보지 않는다. 하위 프로세스(--watch)는
환경 변수로 같은 설정을 물려받는다.
"""
import os
import sys

if "--config" in sys.argv[1:]:
    _i = sys.argv.index("--config")
    os.environ["HARNESS_CONFIG"] = os.path.abspath(os.path.expanduser(sys.argv[_i + 1]))
    del sys.argv[_i:_i + 2]

_here = os.path.dirname(os.path.abspath(__file__))
_found = None
for _cand in [_here, os.path.join(_here, "..", "hooks")]:
    if os.path.isfile(os.path.join(_cand, "harness_config.py")):
        _found = _cand
        break
if not _found:
    _d = _here
    while True:
        _cand = os.path.join(_d, ".claude", "hooks")
        if os.path.isfile(os.path.join(_cand, "harness_config.py")):
            _found = _cand
            break
        _up = os.path.dirname(_d)
        if _up == _d:
            break
        _d = _up
if not _found:
    sys.exit("harness_config.py 를 못 찾았다 — 운영 저장소 루트 .claude/hooks/ 에 훅을 먼저 깔아라")
sys.path.insert(0, os.path.normpath(_found))
