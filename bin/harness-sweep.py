"""감시 순회: 지난 확인 뒤 새로 생긴 것만 출력한다. 모델을 부르지 않는다.

    python <harness_dir>/bin/harness-sweep.py          새 소식만
    python <harness_dir>/bin/harness-sweep.py --since 2026-10-28T09:00+09:00
    python <harness_dir>/bin/harness-sweep.py --dry    확인 시각을 저장하지 않음

본다:
  GitLab  내가 올린 열린 MR — 남이 단 새 글, 승인 변화, 파이프라인 실패, 충돌, 머지 · 닫힘
          (남의 MR 리뷰는 리뷰 세션 몫이라 보지 않는다)
  Jira    내가 올렸거나 맡은 티켓 — 남이 단 새 댓글, 상태 변화, 처음 보는 내 배정 티켓
          남의 티켓 — 나를 @멘션한 새 댓글
각 줄 끝에 보드에서 찾은 담당 세션(기능 <feature_row><번호> · 인프라 · 배분)을 붙이고,
못 찾으면 「담당 세션 없음 → 배정 필요」로 적는다.
  측정    보드 배분 절 「열린 측정」 표(전 값만 있는 항목)의 관련 MR 이 머지되면 「후 값 잴 차례」를 한 번 알린다

값은 모두 설정(harness.config.json)에서 읽는다 — GitLab 계정 · 프로젝트, Jira 키, 보드 경로와 절 이름, 상태 파일.
확인 시각과 지난 상태는 기기마다 설정 state.sweep 파일에 둔다(레포 밖, 동기화하지 않음).
glab 은 팀 레포 clone 안에서 돈다. 위치는 설정 team_repo.env 환경 변수 또는 team_repo.candidates 에서 찾는다.
"""

import datetime as dt
import json
import os
import re
import subprocess
import sys
import urllib.parse

import _harness_path  # noqa: F401
import harness_config as cfg
import jira

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def _tz(s):
    sign = -1 if s.startswith("-") else 1
    h, m = s.lstrip("+-").split(":")
    return dt.timezone(sign * dt.timedelta(hours=int(h), minutes=int(m)))


ME_GITLAB = cfg.get("gitlab.me")
PROJECT = cfg.get("jira.project_key")
MR_URL = cfg.mr_url()
JIRA_URL = cfg.jira_url()
STATE_FILE = cfg.state_file("sweep")
REPO_CANDIDATES = cfg.get("team_repo.candidates", [])
REPO_ENV = cfg.get("team_repo.env") or "PROJECT_REPO"
KST = _tz(cfg.get("timezone") or "+09:00")
BOARD = str(cfg.path("paths.board"))
B = cfg.get("board") or {}


def repo_dir():
    p = os.environ.get(REPO_ENV)
    if p:
        return p
    for c in REPO_CANDIDATES:
        c = os.path.expanduser(c)
        if os.path.isdir(os.path.join(c, ".git")):
            return c
    jira.die("팀 레포 clone 을 못 찾았다", "%s 에 경로를 넣어라" % REPO_ENV)


def glab(path):
    env = dict(os.environ, MSYS_NO_PATHCONV="1")
    p = subprocess.run(["glab", "api", path], cwd=repo_dir(), env=env,
                       capture_output=True, text=True, encoding="utf-8")
    if p.returncode != 0:
        jira.die("glab api %s — %s" % (path, (p.stderr or p.stdout).strip()[:300]))
    return json.loads(p.stdout or "null")


def when(s):
    """GitLab · Jira 시각 문자열을 aware datetime 으로."""
    s = s.replace("Z", "+00:00")
    if len(s) > 5 and s[-5] in "+-" and s[-3] != ":":  # Jira: +0900
        s = s[:-2] + ":" + s[-2:]
    return dt.datetime.fromisoformat(s)


def short(t):
    return when(t).astimezone(KST).strftime("%m/%d %H:%M")


def first_line(body, n=90):
    line = " ".join((body or "").split())
    return line if len(line) <= n else line[: n - 1] + "…"


def board_sections():
    """보드를 (담당 이름, 글) 목록으로. 기능 절은 행마다 <feature_row><번호>."""
    try:
        text = open(BOARD, encoding="utf-8").read()
    except OSError:
        return []
    heads = [(B.get("dispatch_heading", "배분"), "배분"), (B.get("review_heading", "리뷰 세션"), "리뷰"),
             (B.get("infra_heading", "인프라"), "인프라"), (B.get("feature_heading", "기능 세션"), "기능")]
    row = re.compile(r"\| %s(\d+) \|" % re.escape(B.get("feature_row", "F")))
    out, name = [], None
    for line in text.splitlines():
        if line.startswith("## "):
            h = line[3:]
            name = next((who for prefix, who in heads if h.startswith(prefix)), None)
            continue
        if not name:
            continue
        if name == "기능":
            m = row.match(line)
            if m:
                out.append(("기능 " + B.get("feature_row", "F") + m.group(1), line))
            continue
        out.append((name, line))
    return out


def owner(sections, ticket=None, mr=None):
    if ticket:
        n = ticket.split("-")[-1]
        for who, _ in sections:
            if who == "기능 " + B.get("feature_row", "F") + n:
                return who
        pat = re.compile(r"(?<![\d!])(?:%s-|-|#)%s(?!\d)" % (re.escape(PROJECT), n))
    else:
        pat = re.compile(r"!%d(?!\d)" % mr)
    for pref in ("기능", "인프라", "배분"):
        for who, line in sections:
            if who.startswith(pref) and pat.search(line):
                return who
    return None


def tag(who):
    return "[담당: %s]" % who if who else "[담당 세션 없음 → 배정 필요]"


def load_state():
    try:
        return json.load(open(STATE_FILE, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def sweep_gitlab(since, state, out, sections):
    old = state.get("mrs", {})
    now_mrs = {}
    mine = glab("projects/:id/merge_requests?state=opened&author_username=%s&per_page=50" % ME_GITLAB)
    tracked = {m["iid"]: m for m in mine}
    # 지난번엔 열려 있었는데 이번엔 목록에 없는 MR: 머지 · 닫힘
    for iid in old:
        if int(iid) not in tracked:
            m = glab("projects/:id/merge_requests/%s" % iid)
            if m["state"] != "opened":
                out.append("MR !%s %s — %s (%s) %s %s" % (iid, m["state"], first_line(m["title"], 50),
                           short(m.get("merged_at") or m.get("closed_at") or m["updated_at"]), MR_URL % int(iid),
                           tag(owner(sections, mr=int(iid)))))
    for iid, m in sorted(tracked.items()):
        lines = []
        prev = old.get(str(iid), {})
        approvals = glab("projects/:id/merge_requests/%d/approvals" % iid)
        approved = sorted(a["user"]["username"] for a in approvals.get("approved_by", []))
        if prev and approved != prev.get("approved_by", []):
            lines.append("승인 " + (", ".join(approved) or "없음(취소됨)"))
        pipe = (m.get("head_pipeline") or {}).get("status")
        if pipe is None:
            pipe = (glab("projects/:id/merge_requests/%d" % iid).get("head_pipeline") or {}).get("status")
        if pipe == "failed" and prev.get("pipeline") != "failed":
            lines.append("파이프라인 실패")
        if m.get("has_conflicts") and not prev.get("conflict"):
            lines.append("main 과 충돌")
        if when(m["updated_at"]) > since:
            notes = glab("projects/:id/merge_requests/%d/notes?sort=desc&order_by=created_at&per_page=50" % iid)
            for n in reversed(notes):
                if n.get("system") or n["author"]["username"] == ME_GITLAB or when(n["created_at"]) <= since:
                    continue
                lines.append("%s %s: %s (note_%d)" % (short(n["created_at"]), n["author"]["username"],
                                                     first_line(n["body"]), n["id"]))
        if lines:
            out.append("MR !%d %s %s %s" % (iid, first_line(m["title"], 50), MR_URL % iid, tag(owner(sections, mr=iid))))
            out.extend("  - " + x for x in lines)
        now_mrs[str(iid)] = {"approved_by": approved, "pipeline": pipe, "conflict": bool(m.get("has_conflicts"))}
    state["mrs"] = now_mrs


def open_measures():
    """보드 「열린 측정」 표를 (항목, 전 값, 관련, 담당) 목록으로."""
    try:
        lines = open(BOARD, encoding="utf-8").read().splitlines()
    except OSError:
        return []
    marker = B.get("measure_marker", "**열린 측정**")
    rows, inside = [], False
    for line in lines:
        if line.startswith(marker):
            inside = True
            continue
        if not inside:
            continue
        if line.startswith("**") or line.startswith("## "):
            break
        if not line.startswith("|") or line.startswith("|---") or line.startswith("| 항목 |"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 4:
            rows.append(cells[:4])
    return rows


def sweep_measures(state, out):
    told = set(state.get("measure_told", []))
    now = set()
    for item, before, related, who in open_measures():
        for n in re.findall(r"!(\d+)", related):
            key = "%s|%s" % (item, n)
            now.add(key)
            if key in told:
                continue
            m = glab("projects/:id/merge_requests/%s" % n)
            if m.get("state") == "merged":
                out.append("측정 후 값 잴 차례: %s — !%s 머지됨(%s) %s [담당: %s]" % (
                    first_line(item, 50), n, short(m.get("merged_at") or m["updated_at"]), MR_URL % int(n), who or "-"))
                out.append("  - 전 값: %s" % first_line(before))
                told.add(key)
    # 표에서 지워진 행은 기억도 지운다
    state["measure_told"] = sorted(told & now)


def sweep_jira(since, state, out, sections):
    # 프로젝트에서 그사이 바뀐 티켓을 한 번에 읽는다(댓글 본문도 함께, v2라 본문이 위키 글이고 멘션은 [~accountid:…]).
    # 내가 올렸거나 맡은 티켓은 새 댓글 · 상태를 모두 보고, 남의 티켓은 나를 멘션한 새 댓글만 본다
    # (다른 팀 회신이 남의 티켓에 달려 순회가 놓친 일이 있었다).
    me = jira.call("GET", "myself", api=3)["accountId"]
    mention = "[~accountid:%s]" % me
    jql = ('project = %s AND updated >= "%s" ORDER BY updated DESC'
           % (PROJECT, (since - dt.timedelta(minutes=1)).astimezone(KST).strftime("%Y-%m-%d %H:%M")))
    issues, token = [], None
    while True:
        q = {"jql": jql, "maxResults": "100", "fields": "summary,status,assignee,reporter,comment"}
        if token:
            q["nextPageToken"] = token
        r = jira.call("GET", "search/jql?" + urllib.parse.urlencode(q), api=2)
        issues += r.get("issues", [])
        token = r.get("nextPageToken")
        if not token:
            break
    old = state.get("jira", {})
    first_run = not old
    for i in issues:
        key, f = i["key"], i["fields"]
        lines = []
        st = f["status"]["name"]
        mine = (f.get("assignee") or {}).get("accountId") == me
        scope = mine or (f.get("reporter") or {}).get("accountId") == me
        if scope:
            if key in old and old[key] != st:
                lines.append("상태 %s → %s" % (old[key], st))
            if mine and key not in old and not first_run:
                lines.append("처음 보는 내 배정 티켓")
            old[key] = st
        c = f.get("comment") or {}
        comments = c.get("comments", [])
        if c.get("total", 0) > len(comments):
            comments = jira.call("GET", "issue/%s/comment?orderBy=-created&maxResults=20" % key).get("comments", [])[::-1]
        for cm in comments:
            if cm["author"].get("accountId") == me or when(cm["created"]) <= since:
                continue
            if scope:
                lines.append("%s %s: %s" % (short(cm["created"]), cm["author"]["displayName"], first_line(cm["body"])))
            elif mention in (cm.get("body") or ""):
                lines.append("나를 멘션 — %s %s: %s" % (short(cm["created"]), cm["author"]["displayName"], first_line(cm["body"])))
        if lines:
            who = (f.get("assignee") or {}).get("displayName", "-")
            out.append("Jira %s (%s) %s %s %s" % (key, who, first_line(f["summary"], 50), JIRA_URL % key,
                                                  tag(owner(sections, ticket=key)) if scope else "[남의 티켓]"))
            out.extend("  - " + x for x in lines)
    state["jira"] = old


def main(args):
    state = load_state()
    started = dt.datetime.now(KST)
    if "--since" in args:
        since = when(args[args.index("--since") + 1])
    elif state.get("last"):
        since = when(state["last"])
    else:
        since = started - dt.timedelta(hours=12)
    out = []
    sections = board_sections()
    sweep_gitlab(since, state, out, sections)
    sweep_measures(state, out)
    sweep_jira(since, state, out, sections)
    print("순회 %s (지난 확인 %s 이후)" % (started.strftime("%m/%d %H:%M"), since.astimezone(KST).strftime("%m/%d %H:%M")))
    print("\n".join(out) if out else "새 소식 없음")
    if "--dry" not in args:
        state["last"] = started.isoformat()
        json.dump(state, open(STATE_FILE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main(sys.argv[1:])
