def test_creator_joins_their_team(client, users):
    r = client.post("/teams", json={"name": "platform", "description": "API and auth"}, headers=users["member"]["h"])
    assert r.status_code == 201
    assert [m["username"] for m in r.json()["members"]] == ["maya"]


def test_team_names_are_unique(client, users):
    client.post("/teams", json={"name": "platform"}, headers=users["member"]["h"])
    r = client.post("/teams", json={"name": "Platform"}, headers=users["admin"]["h"])
    assert r.status_code == 409


def test_viewer_cannot_create_team(client, users):
    assert client.post("/teams", json={"name": "x-team"}, headers=users["viewer"]["h"]).status_code == 403


def test_only_team_members_or_admins_manage_membership(client, users):
    team = client.post("/teams", json={"name": "infra"}, headers=users["admin"]["h"]).json()
    # maya is not on the infra team, so she cannot add people to it
    r = client.post(
        f"/teams/{team['id']}/members", json={"user_id": users["member"]["id"]}, headers=users["member"]["h"]
    )
    assert r.status_code == 403
    r = client.post(
        f"/teams/{team['id']}/members", json={"user_id": users["member"]["id"]}, headers=users["admin"]["h"]
    )
    assert r.status_code == 200
    assert {m["username"] for m in r.json()["members"]} == {"sai", "maya"}


def test_remove_member(client, users):
    team = client.post("/teams", json={"name": "core"}, headers=users["admin"]["h"]).json()
    client.post(f"/teams/{team['id']}/members", json={"user_id": users["member"]["id"]}, headers=users["admin"]["h"])
    r = client.delete(f"/teams/{team['id']}/members/{users['member']['id']}", headers=users["admin"]["h"])
    assert r.status_code == 204
    members = client.get(f"/teams/{team['id']}", headers=users["viewer"]["h"]).json()["members"]
    assert [m["username"] for m in members] == ["sai"]


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}
