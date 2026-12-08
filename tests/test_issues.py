import pytest


def make_team(client, headers, name="platform"):
    r = client.post("/teams", json={"name": name}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


def make_issue(client, headers, **fields):
    body = {"title": "Login fails with expired refresh token", **fields}
    r = client.post("/issues", json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


# ---------- role-based access ----------


def test_unauthenticated_requests_are_rejected(client):
    assert client.get("/issues").status_code == 401
    assert client.post("/issues", json={"title": "x"}).status_code == 401


def test_viewer_can_read_but_not_write(client, users):
    issue = make_issue(client, users["member"]["h"])
    vh = users["viewer"]["h"]
    assert client.get("/issues", headers=vh).status_code == 200
    assert client.get(f"/issues/{issue['id']}", headers=vh).status_code == 200
    assert client.post("/issues", json={"title": "Nope"}, headers=vh).status_code == 403
    assert client.patch(f"/issues/{issue['id']}", json={"status": "closed"}, headers=vh).status_code == 403
    assert client.post(f"/issues/{issue['id']}/comments", json={"body": "hi"}, headers=vh).status_code == 403


def test_only_admin_can_delete(client, users):
    issue = make_issue(client, users["member"]["h"])
    assert client.delete(f"/issues/{issue['id']}", headers=users["member"]["h"]).status_code == 403
    assert client.delete(f"/issues/{issue['id']}", headers=users["admin"]["h"]).status_code == 204
    assert client.get(f"/issues/{issue['id']}", headers=users["admin"]["h"]).status_code == 404


# ---------- create and validate ----------


def test_create_issue_sets_reporter_defaults_and_labels(client, users):
    issue = make_issue(client, users["member"]["h"], labels=["Auth", " bug ", "auth"])
    assert issue["reporter"]["username"] == "maya"
    assert issue["status"] == "open"
    assert issue["priority"] == "medium"
    assert sorted(issue["labels"]) == ["auth", "bug"]


@pytest.mark.parametrize(
    "body",
    [{"title": ""}, {"title": "   "}, {"title": "x", "priority": "urgent"}, {"title": "x" * 201}],
)
def test_create_issue_validation(client, users, body):
    assert client.post("/issues", json=body, headers=users["member"]["h"]).status_code == 422


def test_create_issue_with_unknown_team_is_422(client, users):
    r = client.post("/issues", json={"title": "x", "team_id": 999}, headers=users["member"]["h"])
    assert r.status_code == 422


# ---------- assignment rules ----------


def test_assignee_must_be_on_the_issue_team(client, users):
    mh = users["member"]["h"]
    team = make_team(client, mh)  # maya creates the team and is its only member
    issue = make_issue(client, mh, team_id=team["id"])

    r = client.post(f"/issues/{issue['id']}/assign", json={"assignee_id": users["admin"]["id"]}, headers=mh)
    assert r.status_code == 422
    assert "not a member" in r.json()["detail"]

    client.post(f"/teams/{team['id']}/members", json={"user_id": users["admin"]["id"]}, headers=mh)
    r = client.post(f"/issues/{issue['id']}/assign", json={"assignee_id": users["admin"]["id"]}, headers=mh)
    assert r.status_code == 200
    assert r.json()["assignee"]["username"] == "sai"


def test_viewers_cannot_be_assigned(client, users):
    issue = make_issue(client, users["member"]["h"])
    r = client.post(
        f"/issues/{issue['id']}/assign", json={"assignee_id": users["viewer"]["id"]}, headers=users["member"]["h"]
    )
    assert r.status_code == 422


def test_unassign(client, users):
    mh = users["member"]["h"]
    issue = make_issue(client, mh, assignee_id=users["member"]["id"])
    r = client.post(f"/issues/{issue['id']}/assign", json={"assignee_id": None}, headers=mh)
    assert r.status_code == 200
    assert r.json()["assignee"] is None


def test_moving_team_requires_assignee_on_new_team(client, users):
    mh = users["member"]["h"]
    platform = make_team(client, mh, "platform")
    infra = make_team(client, users["admin"]["h"], "infra")
    issue = make_issue(client, mh, team_id=platform["id"], assignee_id=users["member"]["id"])

    r = client.patch(f"/issues/{issue['id']}", json={"team_id": infra["id"]}, headers=mh)
    assert r.status_code == 422

    r = client.patch(
        f"/issues/{issue['id']}",
        json={"team_id": infra["id"], "assignee_id": users["admin"]["id"]},
        headers=mh,
    )
    assert r.status_code == 200
    assert r.json()["team_id"] == infra["id"]
    assert r.json()["assignee"]["username"] == "sai"


# ---------- search ----------


@pytest.fixture()
def seeded(client, users):
    mh = users["member"]["h"]
    make_issue(client, mh, title="Login fails with expired refresh token", priority="high", labels=["auth", "bug"])
    make_issue(client, mh, title="Add pagination to search", priority="medium", labels=["api"])
    make_issue(client, mh, title="Docker image too large", priority="low", description="login image is 900 MB")
    last = make_issue(client, mh, title="Crash on 100% CPU", priority="critical")
    client.patch(f"/issues/{last['id']}", json={"status": "closed"}, headers=mh)
    return mh


def test_search_matches_title_and_description(client, seeded):
    r = client.get("/issues", params={"q": "LOGIN"}, headers=seeded).json()
    assert r["total"] == 2


def test_search_escapes_like_wildcards(client, seeded):
    r = client.get("/issues", params={"q": "100%"}, headers=seeded).json()
    assert [i["title"] for i in r["items"]] == ["Crash on 100% CPU"]
    assert client.get("/issues", params={"q": "%"}, headers=seeded).json()["total"] == 1


def test_filters(client, seeded):
    assert client.get("/issues", params={"status": "closed"}, headers=seeded).json()["total"] == 1
    assert client.get("/issues", params={"priority": "high"}, headers=seeded).json()["total"] == 1
    assert client.get("/issues", params={"label": "AUTH"}, headers=seeded).json()["total"] == 1
    assert client.get("/issues", params={"unassigned": True}, headers=seeded).json()["total"] == 4


def test_sort_by_priority(client, seeded):
    r = client.get("/issues", params={"sort": "-priority"}, headers=seeded).json()
    assert [i["priority"] for i in r["items"]] == ["critical", "high", "medium", "low"]


def test_pagination(client, seeded):
    page1 = client.get("/issues", params={"limit": 3, "offset": 0}, headers=seeded).json()
    page2 = client.get("/issues", params={"limit": 3, "offset": 3}, headers=seeded).json()
    assert page1["total"] == page2["total"] == 4
    assert len(page1["items"]) == 3 and len(page2["items"]) == 1
    ids = {i["id"] for i in page1["items"]} | {i["id"] for i in page2["items"]}
    assert len(ids) == 4
    assert client.get("/issues", params={"limit": 101}, headers=seeded).status_code == 422


# ---------- activity history ----------


def test_activity_history_records_every_change(client, users):
    mh = users["member"]["h"]
    issue = make_issue(client, mh)
    iid = issue["id"]
    client.patch(f"/issues/{iid}", json={"status": "in_progress", "priority": "high"}, headers=mh)
    client.post(f"/issues/{iid}/assign", json={"assignee_id": users["member"]["id"]}, headers=mh)
    client.patch(f"/issues/{iid}", json={"labels": ["bug"]}, headers=mh)
    client.post(f"/issues/{iid}/comments", json={"body": "Reproduced on staging"}, headers=mh)
    client.patch(f"/issues/{iid}", json={"status": "in_progress"}, headers=mh)  # no change, no event

    events = client.get(f"/issues/{iid}/activity", headers=users["viewer"]["h"]).json()
    assert [e["action"] for e in events] == [
        "created",
        "status_changed",
        "priority_changed",
        "assigned",
        "labels_changed",
        "commented",
    ]
    assert events[1]["detail"] == "open -> in_progress"
    assert events[3]["detail"] == "nobody -> maya"
    assert all(e["actor"]["username"] == "maya" for e in events)


def test_comments_are_listed_in_order(client, users):
    mh = users["member"]["h"]
    iid = make_issue(client, mh)["id"]
    for body in ("first", "second"):
        client.post(f"/issues/{iid}/comments", json={"body": body}, headers=mh)
    comments = client.get(f"/issues/{iid}/comments", headers=mh).json()
    assert [c["body"] for c in comments] == ["first", "second"]


def test_deleting_issue_removes_its_history(client, users):
    iid = make_issue(client, users["member"]["h"])["id"]
    client.delete(f"/issues/{iid}", headers=users["admin"]["h"])
    assert client.get(f"/issues/{iid}/activity", headers=users["admin"]["h"]).status_code == 404


def test_missing_issue_is_404(client, users):
    assert client.get("/issues/12345", headers=users["viewer"]["h"]).status_code == 404
