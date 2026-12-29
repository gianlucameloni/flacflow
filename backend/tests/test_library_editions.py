from test_library import add, index, refresh, tagged


def test_decisions_survive_reindex_and_favorites_are_private(client, settings, make_flac):
    root = settings.export_flac / "Collection"
    for name in ("Spectrum", "Spectrum (Expanded Edition)", "Spectrum (2024 Remaster)"):
        tagged(make_flac, root / name / "01.flac", title=name, album=name)
    folder = add(client, root)
    albums = {row["title"]: row["id"] for row in index(client)["items"]}
    aid, other, remaster = [albums[n] for n in ("Spectrum", "Spectrum (Expanded Edition)", "Spectrum (2024 Remaster)")]
    url = f"/api/library/albums/{aid}/editions"

    def choices(profile=1):
        response = client.get(url, params={"profile_id": profile})
        assert response.status_code == 200, response.text
        return {r["id"]: r for r in response.json()["items"]}

    def choose(action, target=other):
        response = client.post(url, json={"other": target, "action": action})
        assert response.status_code == 200, response.text

    assert choices()[other]["state"] == "suggestion"
    choose("reject")
    assert choices()[other]["state"] == "rejected"
    choose("restore")
    choose("edition")
    choose("quality", remaster)
    rows = choices()
    assert rows[aid]["edition"] == rows[remaster]["edition"] != rows[other]["edition"]
    choose("prefer")
    assert choices()[other]["preferred"]
    second = client.post("/api/library/listeners", json={"name": "Anna"}).json()["id"]
    assert not any(r["preferred"] for r in choices(second).values())
    (root / "Spectrum (Expanded Edition)").rename(root / "Moved")
    assert refresh(client, folder)["status"] == "done"
    preferred = next(r for r in choices().values() if r["preferred"])
    assert preferred["available"] and preferred["folder"].endswith("Moved")
    choose("separate", preferred["id"])
    assert choices()[preferred["id"]]["state"] == "rejected"
    assert not any(r["preferred"] for r in choices().values())


def test_unavailable_favorite_never_falls_back_or_relinks_to_ambiguous_copies(client, settings, make_flac):
    import shutil

    root = settings.export_flac
    tagged(make_flac, root / "One" / "01.flac", album="Spectrum")
    tagged(make_flac, root / "Two" / "01.flac", album="Spectrum (Expanded Edition)")
    add(client, root / "One")
    folder = add(client, root / "Two")
    aid, other = [r["id"] for r in sorted(index(client)["items"], key=lambda r: r["title"])]
    url = f"/api/library/albums/{aid}/editions"
    for action in ("edition", "prefer"):
        assert client.post(url, json={"other": other, "action": action}).is_success
    assert client.delete(f"/api/library/folders/{folder}").is_success

    def preferred():
        [choice] = [r for r in client.get(url).json()["items"] if r["preferred"]]
        return choice

    assert not preferred()["available"] and preferred()["id"] is None
    for name in ("Copy1", "Copy2"):
        shutil.copytree(root / "Two", root / "Moved" / name)
    folder = add(client, root / "Moved")
    assert preferred()["id"] is None
    shutil.rmtree(root / "Moved" / "Copy2")
    refresh(client, folder)
    assert preferred()["available"] and preferred()["id"] != other
