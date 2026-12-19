"""리뷰 세션 순회: 나를 리뷰어로 둔 MR 중 지금 리뷰할 것과 치울 리뷰용 worktree를 낸다. 모델을 부르지 않는다.

    python <harness_dir>/bin/harness-review-queue.py
    python <harness_dir>/bin/harness-review-queue.py --worktree <레포>-rv339 339 354 355
        리뷰용 worktree 와 그 worktree 로 본 MR 들을 적어 둔다(워커가 worktree 를 만들면 바로 부른다)
    python <harness_dir>/bin/harness-review-queue.py --forget <레포>-rv339
        worktree 를 치운 뒤 기록에서 뺀다
    python <harness_dir>/bin/harness-review-queue.py --seen 357 93337fa4
        정리 글 첫 줄에 그 MR 머리 커밋이 없을 때(승인 뒤 커밋을 확인했을 때 포함), 본 커밋을 따로 적어 둔다
    python <harness_dir>/bin/harness-review-queue.py --ack 357
        승인한 MR 의 작성자 글을 읽었고 답할 것이 없을 때 읽음으로 적는다
    python <harness_dir>/bin/harness-review-queue.py --watch [--every 5] [--max 28]
        Monitor 용 감시 모드. 5분마다 큐를 보고 새 할 일이 생기면 한 줄 내고 끝, 28분 동안 없으면
        「할 일 없음」 한 줄 내고 끝. 할 일이 없는 동안은 출력이 없어 세션을 깨우지 않는다

리뷰할 것:
  새 리뷰  나를 리뷰어로 둔 열린 MR(Draft 제외)에 내 「<summary_prefix>」 글이 없음
  재리뷰   승인하지 않은 MR(보류)에서 내 마지막 「<summary_prefix>(<커밋>)」 뒤로 머리 커밋이 바뀜
  작성자 답 새 커밋은 없지만 내 마지막 글 뒤로 작성자가 글 · 답글을 닮(보류 MR)
  나머지는 내지 않는다
승인한 MR 은 재리뷰하지 않는다(승인 = 작성자 판단으로 반영 뒤 머지).
  승인 뒤 커밋  승인한 MR 에 본 커밋 뒤로 새 커밋 → 커밋 제목만 내고, 리뷰 세션이 「~ 반영」 한 줄 확인 뒤 --seen 으로 적는다(게시 없음)
  확인 요청    승인한 MR 에 내 마지막 글 뒤로 작성자 글 → 리뷰 세션이 직접 읽고 짧게 답(하위 에이전트 없음)
MR 은 타겟 브랜치를 따라 스택으로 묶고, 스택 맨 위 브랜치를 함께 낸다(워커 하나 = 스택 하나).
치울 것: 기록한 worktree 중 본 MR 이 모두 머지 · 닫힘인 것.

값은 설정(harness.config.json)에서 읽는다 — GitLab 계정 · 프로젝트, 정리 글 머리말(review.summary_prefix), 상태 파일.
기록은 기기마다 설정 state.review_queue 파일.
"""

import datetime as dt
import json
import os
import re
import subprocess
import sys
import time

import _harness_path  # noqa: F401
import harness_config as cfg

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ME = cfg.get("gitlab.me")
MR_URL = cfg.mr_url()
STATE_FILE = cfg.state_file("review_queue")
REPO_CANDIDATES = cfg.get("team_repo.candidates", [])
REPO_ENV = cfg.get("team_repo.env") or "PROJECT_REPO"
SUMMARY = re.compile(r"^(?:재)?%s\(([0-9a-f]{7,40})" % re.escape(cfg.get("review.summary_prefix") or "리뷰 정리"))
TZ = cfg.get("timezone") or "+09:00"


def repo_dir():
    p = os.environ.get(REPO_ENV)
    if p:
        return p
    for c in REPO_CANDIDATES:
        c = os.path.expanduser(c)
        if os.path.isdir(os.path.join(c, ".git")):
            return c
    sys.exit("팀 레포 clone 을 못 찾았다 — %s 에 경로를 넣어라" % REPO_ENV)


def glab(path):
    p = subprocess.run(["glab", "api", path], cwd=repo_dir(), env=dict(os.environ, MSYS_NO_PATHCONV="1"),
                       capture_output=True, text=True, encoding="utf-8")
    if p.returncode != 0:
        sys.exit("glab api %s — %s" % (path, (p.stderr or p.stdout).strip()[:300]))
    return json.loads(p.stdout or "null")


def load():
    try:
        return json.load(open(STATE_FILE, encoding="utf-8"))
    except (OSError, ValueError):
        return {"worktrees": {}}


def save(st):
    json.dump(st, open(STATE_FILE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


def now_local():
    """GitLab 글 시각과 문자열로 맞댈 수 있게 설정 timezone 꼴로 적는다. UTC(Z)로 적으면 시차만큼 앞선 것으로 읽혀 읽음이 먹지 않는다."""
    sign = -1 if TZ.startswith("-") else 1
    h, m = TZ.lstrip("+-").split(":")
    tz = dt.timezone(sign * dt.timedelta(hours=int(h), minutes=int(m)))
    return dt.datetime.now(tz).strftime("%Y-%m-%dT%H:%M:%S.999") + TZ


def review_state(m, st):
    """('새 리뷰' | '재리뷰' | '작성자 답' | '승인 뒤 커밋' | '확인 요청' | None, 마지막으로 본 커밋)"""
    iid = m["iid"]
    approved = [a["user"]["username"] for a in glab("projects/:id/merge_requests/%d/approvals" % iid).get("approved_by", [])]
    notes = glab("projects/:id/merge_requests/%d/notes?sort=desc&order_by=created_at&per_page=100" % iid)
    seen = next((SUMMARY.match(n["body"]).group(1) for n in notes
                 if n["author"]["username"] == ME and SUMMARY.match(n["body"] or "")), None)
    extra = st.get("seen", {}).get(str(iid))
    if extra and m["sha"].startswith(extra):
        seen = extra
    if ME in approved:
        # 승인한 MR 은 재리뷰하지 않는다 — 새 커밋은 확인만, 작성자 글은 확인 요청으로
        mine = next((n["created_at"] for n in notes if n["author"]["username"] == ME and not n["system"]), "")
        mine = max(mine, st.get("acked", {}).get(str(iid), ""))
        if any(n["author"]["username"] == m["author"]["username"] and not n["system"]
               and n["created_at"] > mine for n in notes):
            return "확인 요청", seen
        if seen and not m["sha"].startswith(seen):
            return "승인 뒤 커밋", seen
        return None, seen
    if not seen:
        return "새 리뷰", None
    if not m["sha"].startswith(seen):
        return "재리뷰", seen
    # 새 커밋은 없어도 내 마지막 글 뒤로 작성자가 글 · 답글을 달았으면(확인 요청 등) 살핀다
    mine = next((n["created_at"] for n in notes if n["author"]["username"] == ME and not n["system"]), "")
    if any(n["author"]["username"] == m["author"]["username"] and not n["system"]
           and n["created_at"] > mine for n in notes):
        return "작성자 답", seen
    return None, seen


def stacks(mrs):
    """타겟 브랜치를 따라 묶는다. 스택 = 아래(→ main 쪽)부터 위로."""
    by_src = {m["source_branch"]: m for m in mrs}
    kids = {}
    for m in mrs:
        kids.setdefault(m["target_branch"], []).append(m)
    roots = [m for m in mrs if m["target_branch"] not in by_src]
    # 한 브랜치를 두 MR 이 대상으로 삼으면(갈래) 갈래마다 따로 낸다. 첫 갈래만 따라가면 나머지 MR 이 큐에서 빠진다
    out = []

    def walk(chain):
        nxt = kids.get(chain[-1]["source_branch"], [])
        if not nxt:
            out.append(chain)
        for k in sorted(nxt, key=lambda x: x["iid"]):
            walk(chain + [k])
    for r in sorted(roots, key=lambda x: x["iid"]):
        walk([r])
    return out


def watch(args):
    """Monitor 로 띄우는 감시 모드. 몇 분마다 큐를 보고, 할 일이 새로 생기면 한 줄만 내고 끝난다.

    할 일이 없는 동안에는 아무것도 내지 않아 세션(모델)을 깨우지 않는다. Monitor 는 길어야 30분이면 끝나므로
    --max 분이 지나면 「할 일 없음」 한 줄을 내고 끝나고, 세션이 그때 다시 띄운다.
    지난번에 알린 것과 같은 할 일은 다시 알리지 않는다(세션이 일부러 남겨 둔 것으로 계속 깨우지 않게).
    설정은 환경 변수 HARNESS_CONFIG 로 하위 프로세스에 그대로 넘어간다.
    """
    every = int(args[args.index("--every") + 1]) if "--every" in args else 5
    limit = int(args[args.index("--max") + 1]) if "--max" in args else 28
    me = [sys.executable, os.path.abspath(__file__)]
    fails, start = 0, time.time()
    while True:
        p = subprocess.run(me, capture_output=True, text=True, encoding="utf-8")
        if p.returncode != 0:
            fails += 1
            if fails >= 3:
                print("리뷰 큐 감시: 조회 실패 %d번 연속 — %s" % (fails, (p.stderr or p.stdout).strip()[:120]), flush=True)
                return
        else:
            fails = 0
            items = [l for l in p.stdout.splitlines() if l.startswith("- ")]
            if items:
                st = load()
                key = "\n".join(items)
                if st.get("watch_last") != key:
                    st["watch_last"] = key
                    save(st)
                    print("리뷰 큐: 할 일 %d건 — 큐를 다시 돌려 처리(%s)" % (len(items), items[0][2:80]), flush=True)
                    return
        if time.time() - start + every * 60 > limit * 60:
            print("리뷰 큐 감시 끝: %d분 동안 새 할 일 없음 — 다시 띄울 것" % round((time.time() - start) / 60), flush=True)
            return
        time.sleep(every * 60)


def main(args):
    st = load()
    if args[:1] == ["--watch"]:
        watch(args)
        return
    if args[:1] == ["--worktree"]:
        st["worktrees"][args[1]] = [int(x) for x in args[2:]]
        save(st)
        print("기록: %s → %s" % (args[1], args[2:]))
        return
    if args[:1] == ["--seen"]:
        st.setdefault("seen", {})[args[1]] = args[2]
        save(st)
        print("본 커밋: !%s %s" % (args[1], args[2]))
        return
    if args[:1] == ["--ack"]:
        # 확인 요청을 읽었고 답할 것이 없을 때(「반영했어요」 같은 알림) 그 시각까지 본 것으로 적는다
        st.setdefault("acked", {})[args[1]] = now_local()
        save(st)
        print("읽음: !%s" % args[1])
        return
    if args[:1] == ["--forget"]:
        st["worktrees"].pop(args[1], None)
        save(st)
        print("뺌: %s" % args[1])
        return

    # 스택은 내가 리뷰어가 아닌 MR 도 끼어 있을 수 있어 열린 MR 전체로 묶는다
    opened = glab("projects/:id/merge_requests?state=opened&per_page=100")
    mine = {m["iid"] for m in glab("projects/:id/merge_requests?state=opened&reviewer_username=%s&per_page=100" % ME)}
    todo, light, done = [], [], set()
    for chain in stacks(opened):
        items = []
        for m in chain:
            if m["iid"] not in mine or m.get("draft") or m["iid"] in done:
                continue
            done.add(m["iid"])
            kind, seen = review_state(m, st)
            if kind in ("승인 뒤 커밋", "확인 요청"):
                light.append((m, kind, seen))
            elif kind:
                items.append((m, kind, seen))
        if items:
            todo.append((chain, items))
    print("리뷰할 것:" if todo else "리뷰할 것: 없음")
    for chain, items in todo:
        top = chain[-1]
        print("- 스택 맨 위 %s (!%d), 스택 %s" % (top["source_branch"], top["iid"],
              " → ".join("!%d" % m["iid"] for m in chain)))
        for m, kind, seen in items:
            print("  - %s !%d %s → %s, 머리 %s%s, 작성 %s %s" % (
                kind, m["iid"], m["source_branch"], m["target_branch"], m["sha"][:8],
                ", 지난 리뷰 %s" % seen[:8] if seen else "", m["author"]["username"], MR_URL % m["iid"]))
            print("    %s" % m["title"])

    print("승인한 MR 확인만(재리뷰 없음):" if light else "승인한 MR 확인만(재리뷰 없음): 없음")
    for m, kind, seen in light:
        print("- %s !%d 머리 %s, 본 커밋 %s, 작성 %s %s" % (kind, m["iid"], m["sha"][:8], (seen or "-")[:8],
              m["author"]["username"], MR_URL % m["iid"]))
        if kind == "승인 뒤 커밋" and seen:
            for c in glab("projects/:id/merge_requests/%d/commits?per_page=100" % m["iid"]):
                if c["id"].startswith(seen):
                    break
                if not c["title"].startswith("Merge branch"):
                    print("    %s %s" % (c["short_id"], c["title"]))

    # 승인한 MR 에 내 스레드가 열려 있으면 작성자가 머지하지 못한다(정리 글에 작성자가 답하면 스레드가 된다)
    stuck = []
    for m in opened:
        if m["iid"] not in mine:
            continue
        approved = [a["user"]["username"] for a in glab("projects/:id/merge_requests/%d/approvals" % m["iid"]).get("approved_by", [])]
        if ME not in approved:
            continue
        for d in glab("projects/:id/merge_requests/%d/discussions?per_page=100" % m["iid"]):
            n = d["notes"][0]
            if n.get("resolvable") and not n.get("resolved") and n["author"]["username"] == ME:
                stuck.append((m["iid"], d["id"], (n["body"] or "").split("\n")[0][:40]))
    print("해결할 내 스레드(승인한 MR):" if stuck else "해결할 내 스레드(승인한 MR): 없음")
    for iid, did, head in stuck:
        print("- !%d %s %s" % (iid, did, head))

    clean = []
    for wt, iids in st.get("worktrees", {}).items():
        states = [glab("projects/:id/merge_requests/%d" % i)["state"] for i in iids]
        if states and all(s in ("merged", "closed") for s in states):
            clean.append((wt, iids))
    print("치울 worktree:" if clean else "치울 worktree: 없음")
    for wt, iids in clean:
        print("- %s (본 MR %s 모두 머지 · 닫힘)" % (wt, ", ".join("!%d" % i for i in iids)))


if __name__ == "__main__":
    main(sys.argv[1:])
