# agent-harness

팀 프로젝트를 Claude Code 세션 여럿으로 나눠 진행할 때 쓰는 커맨드, 훅, 스크립트, 세션 역할 문서 묶음

설정 파일 하나와 규칙 틀의 프로젝트 장을 채워 개인 운영 저장소에 깔아 쓰고, 왜 이렇게 나눴는지와 무엇이 틀렸는지는 케이스 스터디 [AI 코딩 에이전트에게 일을 맡기되, 판단은 사람이 쥐는 운영 방식](https://github.com/TrossYou/portfolio/blob/main/case-studies/harness.md)에 있음

---

## 세션 역할

| 세션 | 수와 자리 | 맡는 것 |
|---|---|---|
| 배분 `[배분]` | 하나, 데스크톱 앱 | 티켓 배분, 새 세션 첫 멘트, 끝 보고 확인과 `{완료}` 표시, 감시가 넘긴 판단 거리를 사람에게 전달, 하루 정리(`HANDOFF.md`, `/퇴근`) |
| 감시 `[감시]` | 하나, 데스크톱 앱 | 순회 스크립트가 찾은 GitLab과 Jira 새 소식을 담당 세션에 전달하고, 승인을 확인한 MR에 머지를 지시하고, 처음 보는 배정 티켓을 대기 순서에 넣음 |
| 리뷰 `[리뷰]` | 하나, 터미널 | 리뷰 큐 스크립트가 낸 팀원 MR을 스택마다 하위 에이전트에 맡겨 리뷰하고 승인함 |
| 기능 `[영역] 번호(이름)` | 티켓마다 하나 | 구현, MR, 리뷰 반영, 머지, 끝 보고까지 맡고 실무는 하위 에이전트에 넘김 |
| 인프라 `[인프라] 번호(이름)` | 이슈마다 하나 | CI, 서버, 배포 설정을 기능 세션과 같은 절차로 맡음 |

- 세션은 사람이 직접 열고, 기능 세션과는 직접 대화함
- 감시는 사람과 말하지 않고, 머지 승인과 판단 거리만 배분에 한 줄로 보냄
- 동시에 살아 있는 기능, 인프라 세션 수는 설정 `sessions.max_live`로 묶음
- 세션 사이의 상태는 보드(`BOARD.md`)와 인수인계(`HANDOFF.md`) 파일로 넘기고, 각 세션은 보드의 자기 절과 행만 고침
- 운영 세부와 첫 멘트 틀은 [`docs/세션운영.md`](docs/세션운영.md), 규칙 틀은 [`docs/rules.md`](docs/rules.md)

## 스크립트

| 파일 | 하는 일 |
|---|---|
| `bin/harness-sweep.py` | 감시 순회, 지난 확인 뒤 새로 생긴 것만 출력함(내 열린 MR의 새 글, 승인, 파이프라인 실패, 충돌, 머지와 내 Jira 티켓의 새 댓글, 상태, 처음 보는 배정, 남의 티켓에서 나를 멘션한 댓글, 열린 측정 MR의 머지), 줄마다 보드에서 찾은 담당 세션을 붙임 |
| `bin/harness-review-queue.py` | 리뷰 큐, 나를 리뷰어로 둔 MR을 새 리뷰, 재리뷰, 작성자 답으로 나눠 스택으로 묶고 승인한 MR의 새 커밋, 해결할 내 스레드, 치울 리뷰용 worktree를 냄(`--watch`는 할 일이 생길 때만 한 줄 내는 Monitor용 감시 모드) |
| `bin/jira.py` | Jira API 토큰 클라이언트, 내 티켓 목록과 보기, 만들기, 상태 옮기기, 댓글, 진행 중 스프린트 |
| `bin/_harness_path.py` | 스크립트가 훅 폴더의 설정 로더를 찾게 함 |

- 순회와 리뷰 큐는 모델을 부르지 않고 바뀐 것만 출력하고, 그 줄을 읽고 할 일을 정하는 것은 감시와 리뷰 세션임
- 확인 시각과 지난 상태는 기기마다 상태 파일(설정 `state`)에 두고 동기화하지 않음
- GitLab은 팀 레포 clone 안에서 `glab api`로 부름

## 훅

| 파일 | 이벤트 | 하는 일 |
|---|---|---|
| `hooks/harness-gate.py` | PreToolUse | 관문 명령 앞에서 허가 창을 띄우고(아래 「사람의 경계」), 팀 레포에서 내 영역 밖 파일을 고칠 때도 물음 |
| `hooks/harness-context.py` | SessionStart, UserPromptSubmit | 이 프로젝트 세션에만 규칙 정본을 장 단위 조각으로 넣고 운영 저장소를 당김 |
| `hooks/harness-mr-sync.py` | PostToolUse | 팀 레포에 push한 뒤 열린 MR의 설명과 답글을 갱신하라고 알리고, 머지 뒤에는 후 값 측정을 알림 |
| `hooks/harness-record-check.py` | PostToolUse | 작업 기록에 측정 절이 없거나 비어 있으면 경고 |
| `hooks/harness-sync.sh` | Stop | 응답마다 보드, 인수인계, 기록 폴더의 변경분을 커밋하고 push해 다른 기기로 넘김 |
| `hooks/harness_session.py` | 공용 | 제목 태그, 첫 메시지의 키워드, `/출근`과 `/퇴근`으로 이 프로젝트 세션인지 판정 |
| `hooks/harness_config.py` | 공용 | 설정 로더 |
| `hooks/py.sh` | 공용 | `python`이 없고 `python3`만 있는 기기에서도 훅이 돌게 하는 실행기 |
| `hooks/settings.hooks.json` | | `.claude/settings.json`에 합칠 등록 예 |

- 같은 운영 저장소에서 도는 다른 세션에는 규칙이 실리지 않고 자동 커밋도 하지 않으며, 관문은 명령이나 경로에 팀 레포가 보일 때만 걸림
- 훅은 입력을 못 읽거나 예외가 나면 아무것도 하지 않고 세션을 막지 않음
- 커맨드는 `commands/출근.md`(인자 없으면 배분, `감시`, `리뷰`)와 `commands/퇴근.md`(배분의 인수인계, `리뷰`는 자기 절만) 둘

## 사람의 경계

| 관문 | 훅이 멈추는 명령 |
|---|---|
| MR 생성과 머지 | `glab mr create`, `merge`, `close`, `reopen`과 `gh pr create`, `merge`, `close`, MR을 만들거나 자동 머지하는 push 옵션, API 머지 |
| 삭제와 force push | 파일과 폴더 삭제, `git rm`, `git clean`, `git stash drop`, `git reset --hard`, 브랜치 삭제, force push(임시 폴더와 설정한 빌드 산출물 삭제는 제외) |
| 배포와 외부 공개 | 설정한 배포 도구 실행, 설정한 추가 명령(운영 DB 변경, 이슈 생성 스크립트 등), 이슈와 문서를 만들고 지우는 MCP 도구 |
| 의존성 추가 | npm, pnpm, yarn, bun, pip의 설치와 제거, `create-*` 같은 생성기 |

- 훅은 막지 않고 묻고(`permissionDecision: ask`), 허가 창에서 사람이 허락하면 그대로 진행됨
- 채팅으로 묻는 것은 main 머지뿐이고, 나머지 관문은 허가 창 클릭으로 넘김
- main 머지 전에는 세션이 리뷰어 승인, 미해결 스레드, 승인 글 안의 머지 전 요청을 직접 조회하고, 승인이 없으면 사람이 허락해도 머지하지 않음
- 일반 push, MR 설명 수정, 답글, 리뷰어 지정, Jira 상태 전환은 관문이 아님
- 무엇을 만들지, 티켓 순서와 범위, 규칙을 바꿀지는 사람이 정하고, 배분과 감시는 위임받은 실행만 함
- 묻는 명령의 목록은 훅이 정본이고, 규칙 문서는 훅을 따라 고침

---

## 쓰는 법

### 파일 놓을 자리

`<운영 저장소>`는 세션을 여는 개인 저장소로 팀 레포와 따로 두고, 팀 레포에는 아무것도 더하지 않음

| 이 저장소 | 놓을 곳 |
|---|---|
| `config/harness.config.example.json` | `<운영 저장소>/.claude/harness.config.json` (채워서 이 이름으로) |
| `hooks/` 전부 | `<운영 저장소>/.claude/hooks/` |
| `hooks/settings.hooks.json`의 `hooks` 항목 | `<운영 저장소>/.claude/settings.json`에 합침 |
| `commands/` 전부 | `<운영 저장소>/.claude/commands/` |
| `bin/` 전부 | `<운영 저장소>/<paths.harness_dir>/bin/` |
| `docs/세션운영.md`, `BOARD.md`, `HANDOFF.md` | `<운영 저장소>/<paths.harness_dir>/` |
| `docs/rules.md` | 설정 `paths.rules`의 경로 |

### 까는 순서

1. **설정 채우기**: `config/harness.config.example.json`을 복사해 `<…>` 칸을 채우고(아래 「설정 칸」), 쓰지 않는 칸은 지우지 않고 빈 값으로 둠
2. **토큰과 로그인**: 기기마다 한 번, Jira API 토큰을 `jira.token_file`에 한 줄로 넣고 팀 레포 clone 안에서 `glab auth status`가 되는지 봄
3. **문서 틀**: `docs/`의 넷을 놓고 `<…>` 자리를 설정 값으로 채운 뒤, `rules.md`의 「프로젝트마다 채운다」 장(기준, Git 컨벤션, 제품 조건)을 쓰고 기록 폴더 `paths.raw_dir`을 만듦
4. **훅**: `hooks/`를 복사하고 `settings.hooks.json`의 `hooks` 항목을 `.claude/settings.json`에 합치되, 규칙 주입 조각 훅의 수는 `context.parts`와 같게 둠
5. **커맨드와 스크립트**: `commands/`와 `bin/`을 복사함
6. **확인**: 아래는 모두 읽기만 함
   - `python <harness_dir>/bin/jira.py whoami`
   - `python <harness_dir>/bin/harness-sweep.py --dry` (`--dry`는 확인 시각을 저장하지 않음)
   - `python <harness_dir>/bin/harness-review-queue.py`
   - 훅은 `{"session_id":"t","session_title":"[배분]","tool_name":"Bash","tool_input":{"command":"npm install x"}}` 같은 표준 입력 JSON 하나를 `python .claude/hooks/harness-gate.py`에 넣어 `permissionDecision: ask`가 나오는지 봄(`HARNESS_SESSION_STATE_DIR`을 임시 폴더로 바꿔 실제 판정 표시를 남기지 않음)
7. **첫 출근**: 데스크톱 앱에서 운영 저장소를 열고 새 세션 첫 입력으로 `/출근`(배분), 다른 새 세션에서 `/출근 감시`, 터미널에서 `claude --name "[리뷰]"` 뒤 `/출근 리뷰`

- 커맨드는 실행할 때 설정을 읽어 `{칸}` 자리를 채우고, 문서 틀은 사람이 먼저 읽으므로 설치 때 `<칸>` 자리를 손으로 채움
- 시험할 때는 `HARNESS_CONFIG` 환경 변수나 스크립트의 `--config <경로>`로 상태 파일만 바꾼 설정 사본을 쓰고, `HARNESS_NO_PULL=1`로 규칙 주입 훅의 당기기를 끔

### 설정 칸

설정은 주석을 달 수 없는 JSON 한 파일이라 칸 설명을 여기 둠

| 칸 | 뜻 |
|---|---|
| `project.name` | 훅 안내문과 커밋 메시지에 나오는 이름 |
| `project.keyword` | 첫 메시지에 이 낱말이 있으면 이 프로젝트 세션으로 판정 |
| `paths.*` | 운영 저장소 루트 기준 경로(하네스 폴더, 기록 폴더, 규칙 정본, 보드, 인수인계, 세션운영, 측정 계획, 보드 보관), 측정 계획이 없으면 빈 값 |
| `team_repo.name` | 팀 레포 폴더 이름, 명령이나 경로, 작업 위치에 보이면 어느 세션이든 관문이 걸리고 push 뒤 MR 알림이 뜸 |
| `team_repo.candidates`, `env` | `glab`을 돌릴 clone 위치 후보와 그것을 덮어쓰는 환경 변수 이름 |
| `team_repo.my_dirs` | 내가 고치는 폴더, 팀 레포에서 이 밖을 고치면 묻고 비우면 검사하지 않음 |
| `gitlab.*` | 호스트, 프로젝트 경로(MR 링크), 내 사용자 이름(내 MR과 리뷰어 판정), 기본 리뷰어 |
| `jira.*` | 사이트, 프로젝트 키, 로그인 이메일, 토큰 파일과 환경 변수, 보드 id, 스프린트 칸, 상태 전이 id |
| `sessions.tags` | 제목에 있으면 이 프로젝트 세션으로 판정하는 태그 |
| `sessions.commands` | 첫 입력이 이 커맨드면 이 프로젝트 세션으로 판정 |
| `sessions.*_tag`, `review_title`, `max_live`, `model`, `*_worktree` | 커맨드와 문서가 읽는 세션 이름, 동시 세션 상한, 모델, worktree 이름 꼴 |
| `board.*` | 보드의 절 제목 앞부분, 기능과 인프라 행 머리 글자, 「열린 측정」 표 표시, 순회가 이것으로 담당 세션을 찾음 |
| `state.*` | 기기마다 레포 밖에 두고 동기화하지 않는 상태 파일(순회 확인 시각, 리뷰 큐 기록, 세션 판정 표시) |
| `loop.watch`, `loop.review` | 감시 순회와 리뷰 순회의 예약 간격 |
| `review.summary_prefix` | 리뷰 정리 글 첫 줄 머리말, 리뷰 큐가 이 줄의 커밋으로 지난 리뷰를 찾음 |
| `record.since`, `pass_words` | 측정 절 검사를 시작하는 날짜(YYMMDD, 새 프로젝트는 0)와 통과로 보는 낱말 |
| `context.parts`, `chunk` | 규칙 정본을 나눠 넣는 조각 수(등록한 조각 훅 수와 같게)와 조각 크기 |
| `gate.deploy_tools` | 배포 도구 목록, 예 `{"tool": "vercel", "what": "Vercel 배포", "read_only": ["ls", "logs"]}`, 실행되는 자리일 때만 묻고 `read_only` 하위 명령은 넘김 |
| `gate.extra_shell_rules` | 더 걸 명령 `[정규식, 관문 번호, 설명]`, 기본으로 `jira.py new`가 들어 있고 다른 언어의 패키지 관리자도 여기에 더함 |
| `gate.build_dirs` | 지워도 묻지 않을 빌드 산출물 폴더 이름 |
| `gate.mcp_write` | 허가 창을 띄울 MCP 도구 이름 정규식 |
| `sync.push_paths` | Stop 훅이 응답마다 커밋하고 push할 경로 |
| `sync.branch` | 당기기와 자동 커밋을 하는 운영 저장소 브랜치(기본 main), worktree에서는 돌지 않음 |
| `sync.log_file` | (선택) 변경 기록 파일, 있으면 하루에 기기당 한 줄을 덧붙임 |
| `timezone` | 순회 출력 시각과 리뷰 큐 `--ack` 시각의 시간대 |
| `root` | (선택) 설정 사본을 다른 곳에 둘 때만 쓰는 운영 저장소 루트 |

### 프로젝트마다 정할 것

설정 칸이 아니라 사람이 정해 `rules.md`와 보드에 적는 것

- 내 영역(팀 레포에서 고치는 폴더)과 읽기만 하는 폴더, 공통 파일을 고칠 때의 합의 방식
- 기능 세션의 영역 태그와 인프라 세션을 둘지
- 동시 세션 상한과 기본 리뷰어, 티켓마다 리뷰어를 고르는 기준
- MR 머지 조건(리뷰어 승인, CI, 스레드 해결)과 MR 크기
- 관문에 더할 배포 도구와 운영 DB 도구, 빌드 산출물 폴더
- 올리기 전 체크리스트와 로컬에서 돌릴 검사 범위
- 측정할 것과 순회 간격

---

## 들어 있지 않은 것

- **GitHub용 순회와 리뷰 큐**: 관문은 `gh pr`도 잡지만 순회, 리뷰 큐, MR 알림은 GitLab(`glab`)과 Jira 기준
- **올리기 전 체크리스트의 항목**: 팀 리뷰 지적에서 나오는 것이라 프로젝트마다 새로 만들고, `rules.md`에는 자리만 있음
- **CI 구성과 검사 명령**: 팀 레포 쪽 일이라 넣지 않음
- **팀 Git 컨벤션, 기술 조건, 마일스톤**: `rules.md`의 빈 장으로만 둠
- **케이스 스터디 뒤쪽에 나오는 장치 일부**: 턴 끝에 맥락 크기를 재는 훅, 비운 세션을 다시 깨우는 절차, 일의 종류별 하위 에이전트 모델 표, 화면 작업의 미리보기 확인 절차는 이 판에 없음
- **실제 세션에서 다시 돌린 확인**: 글로케어에서 돌던 훅과 스크립트를 설정 파일로 읽게 옮기고 세션 이름을 배분과 감시로 바꾼 판이라, 훅은 표준 입력 JSON과 임시 git 저장소로, 순회의 보드 해석은 예시 보드로만 확인했고 실제 Claude Code 세션에 등록하거나 실제 GitLab과 Jira에 붙여 다시 돌리지는 않음
