#!/usr/bin/env python3
"""Jira 를 API 토큰으로 다룬다. 사이트 · 프로젝트 키 · 이메일 · 토큰 위치 · 전이 id 는 설정 jira 칸에서 읽는다.

    python bin/jira.py ls                     내 티켓 (완료 제외)
    python bin/jira.py ls --all               완료까지
    python bin/jira.py ls --jql "..."         직접 JQL
    python bin/jira.py show <KEY>-209         본문 + 코멘트
    python bin/jira.py new "제목" --body-file draft.md [--type Task] [--assignee me|none|<accountId>] [--backlog]
        진행 중 스프린트에 넣는다(설정 jira.sprint_field · board_id 가 있을 때). --backlog 면 넣지 않는다
    python bin/jira.py mv <KEY>-209 doing      설정 jira.transitions 의 이름 또는 전이 id. 이름 없이 부르면 갈 수 있는 곳을 낸다
    python bin/jira.py comment <KEY>-205 --body-file reply.md
    python bin/jira.py sprint                 진행 중 스프린트 id · 이름
    python bin/jira.py whoami

claude.ai 의 Atlassian 커넥터는 OAuth 리프레시 토큰이 회전해, 두 기기가 번갈아 쓰면 한쪽 토큰이 무효가 된다.
API 토큰은 회전하지 않아 두 기기에서 같이 돈다.

토큰은 레포 밖에 둔다.
    1. https://id.atlassian.com/manage-profile/security/api-tokens 에서 발급
    2. 환경 변수(설정 jira.token_env, 기본 JIRA_API_TOKEN)에 넣거나 설정 jira.token_file 에 한 줄로 저장
    3. 기기마다 한 번씩 한다. 환경 변수가 옛 값이면 파일보다 먼저 읽혀 401이 난다

새 티켓 만들기(new)는 팀에 보이는 일이라 관문 훅이 묻게 설정 gate.extra_shell_rules 에 넣어 둔다.
"""
import base64
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

import _harness_path  # noqa: F401
import harness_config as cfg

# 한국어 윈도우의 콘솔 기본 인코딩은 cp949 다.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SITE = str(cfg.get("jira.site") or "").rstrip("/")
PROJECT = cfg.get("jira.project_key")
EMAIL = cfg.get("jira.email")
TOKEN_ENV = cfg.get("jira.token_env") or "JIRA_API_TOKEN"
TOKEN_FILE = os.path.expanduser(str(cfg.get("jira.token_file") or "~/.jira-token"))
TRANSITIONS = cfg.get("jira.transitions") or {}


def die(msg, hint=None):
    print("실패 — %s" % msg)
    if hint:
        print("  %s" % hint)
    sys.exit(1)


def token():
    t = os.environ.get(TOKEN_ENV, "").strip()
    if t:
        return t
    if os.path.exists(TOKEN_FILE):
        t = open(TOKEN_FILE, encoding="utf-8").read().strip()
        if t:
            return t
    die(
        "Jira API 토큰이 없다",
        "https://id.atlassian.com/manage-profile/security/api-tokens 에서 발급한 뒤\n"
        "  %s 에 한 줄로 저장하거나 %s 에 넣어라." % (TOKEN_FILE, TOKEN_ENV),
    )


def call(method, path, body=None, api=2):
    """Jira REST 를 부른다. 쓰기는 api=2 를 쓴다 — v3 는 본문이 ADF 여야 한다."""
    url = "%s/rest/api/%d/%s" % (SITE, api, path.lstrip("/"))
    data = json.dumps(body).encode("utf-8") if body is not None else None
    auth = base64.b64encode(("%s:%s" % (EMAIL, token())).encode("utf-8")).decode("ascii")
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Authorization", "Basic %s" % auth)
    req.add_header("Accept", "application/json")
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read().decode("utf-8")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:600]
        if e.code == 401:
            die("인증 거부 (401)", "토큰이 만료됐거나 이메일이 다르다(%s 환경 변수가 옛 값인지도 본다). 계정: %s" % (TOKEN_ENV, EMAIL))
        die("HTTP %s — %s" % (e.code, detail))
    except urllib.error.URLError as e:
        die("네트워크 — %s" % e.reason)


def body_text(args):
    """--body-file 또는 --body 에서 본문을 읽는다."""
    if "--body-file" in args:
        p = args[args.index("--body-file") + 1]
        if not os.path.exists(p):
            die("본문 파일이 없다 — %s" % p)
        return open(p, encoding="utf-8").read().rstrip()
    if "--body" in args:
        return args[args.index("--body") + 1]
    return None


def opt(args, name, default=None):
    return args[args.index(name) + 1] if name in args else default


def active_sprint():
    """진행 중 스프린트 (id, 이름). 스프린트 칸이 설정에 없거나 못 찾으면 None. 주마다 바뀌므로 쓸 때마다 조회한다."""
    field = cfg.get("jira.sprint_field")
    if not field:
        return None
    jql = "project = %s AND sprint in openSprints()" % PROJECT
    r = call("GET", "search/jql?%s" % urllib.parse.urlencode({"jql": jql, "maxResults": "20", "fields": field}), api=3)
    for i in r.get("issues", []):
        for s in i["fields"].get(field) or []:
            if s.get("state") == "active" and (not cfg.get("jira.board_id") or s.get("boardId") == cfg.get("jira.board_id")):
                return s["id"], s.get("name")
    return None


def cmd_ls(args):
    jql = opt(args, "--jql")
    if not jql:
        jql = "project = %s AND assignee = currentUser()" % PROJECT
        if "--all" not in args:
            jql += " AND statusCategory != Done"
        jql += " ORDER BY key DESC"
    r = call("GET", "search/jql?%s" % urllib.parse.urlencode(
        {"jql": jql, "maxResults": "60", "fields": "summary,status,assignee"}), api=3)
    issues = r.get("issues", [])
    if not issues:
        print("(없다)")
        return
    for i in issues:
        f = i["fields"]
        who = (f.get("assignee") or {}).get("displayName", "-")
        print("  %-18s %-10s %-8s %s" % (i["key"], f["status"]["name"], who, f["summary"]))
    print("\n  %d건" % len(issues))


def cmd_show(args):
    key = args[0]
    r = call("GET", "issue/%s?fields=summary,status,assignee,description,comment" % key)
    f = r["fields"]
    print("=== %s  [%s]" % (key, f["status"]["name"]))
    print("%s" % f["summary"])
    print("%s/browse/%s\n" % (SITE, key))
    if f.get("description"):
        print(f["description"])
    for c in (f.get("comment") or {}).get("comments", []):
        print("\n--- 코멘트 · %s · %s" % (c["author"]["displayName"], c["created"][:16]))
        print(c["body"])


def cmd_new(args):
    if not args:
        die("제목이 없다", 'python bin/jira.py new "제목" --body-file draft.md')
    summary = args[0]
    # 제목 자리에 플래그가 오면 거의 틀림없이 오타다. 티켓은 팀에 보이므로 만들고 나서 고치는 것보다 여기서 멈추는 쪽이 싸다.
    if summary.startswith("-"):
        die("제목이 플래그처럼 생겼다 — %s" % summary, "제목을 첫 인자로 두어라")
    desc = body_text(args[1:])
    fields = {
        "project": {"key": PROJECT},
        "summary": summary,
        "issuetype": {"name": opt(args, "--type", "Task")},
    }
    if desc:
        fields["description"] = desc
    who = opt(args, "--assignee", "me")
    if who == "me":
        fields["assignee"] = {"accountId": call("GET", "myself", api=3)["accountId"]}
    elif who != "none":
        fields["assignee"] = {"accountId": who}
    if "--backlog" not in args:
        sprint = active_sprint()
        if sprint:
            fields[cfg.get("jira.sprint_field")] = sprint[0]
    r = call("POST", "issue", {"fields": fields})
    print("만들었다 — %s" % r["key"])
    print("%s/browse/%s" % (SITE, r["key"]))


def cmd_mv(args):
    key = args[0]
    if len(args) < 2:
        r = call("GET", "issue/%s/transitions" % key)
        print("=== %s 에서 갈 수 있는 곳" % key)
        for t in r.get("transitions", []):
            print("  %-4s %s" % (t["id"], t["name"]))
        return
    tid = TRANSITIONS.get(args[1], args[1])
    call("POST", "issue/%s/transitions" % key, {"transition": {"id": tid}})
    print("옮겼다 — %s -> %s" % (key, args[1]))


def cmd_comment(args):
    key = args[0]
    text = body_text(args[1:])
    if not text:
        die("본문이 없다", "--body-file <경로> 또는 --body '<내용>'")
    call("POST", "issue/%s/comment" % key, {"body": text})
    print("달았다 — %s/browse/%s" % (SITE, key))


def cmd_sprint(args):
    s = active_sprint()
    print("  %s  %s" % s if s else "(진행 중 스프린트를 못 찾았다 — 설정 jira.sprint_field · board_id 확인)")


def cmd_whoami(args):
    me = call("GET", "myself", api=3)
    print("  %s  <%s>" % (me.get("displayName"), me.get("emailAddress")))
    print("  accountId  %s" % me.get("accountId"))


CMDS = {
    "ls": cmd_ls,
    "show": cmd_show,
    "new": cmd_new,
    "mv": cmd_mv,
    "comment": cmd_comment,
    "sprint": cmd_sprint,
    "whoami": cmd_whoami,
}

if __name__ == "__main__":
    argv = sys.argv[1:]
    if not argv or argv[0] not in CMDS:
        print(__doc__)
        sys.exit(0 if not argv else 1)
    # 서브커맨드에는 자기 도움말이 없다. 그대로 두면 `new --help` 가 `--help` 를 제목으로 읽어 티켓을 만든다.
    if argv[1:2] and argv[1] in ("--help", "-h"):
        print(__doc__)
        sys.exit(0)
    CMDS[argv[0]](argv[1:])
