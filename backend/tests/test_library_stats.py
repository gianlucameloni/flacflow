from test_cleanup import album_id
from test_export import open_ws, plan, run_export
from test_export import paths as _paths  # noqa: F401
from test_library import add, tagged


def test_statistics_count_formats_and_filter_queue(client, settings, library):
    open_ws(client)
    run_export(client, plan(client, album_ids=[album_id(client, "Night")]))
    add(client, settings.export_flac)
    add(client, settings.export_mp3)
    data = client.get("/api/library/statistics").json()
    assert data["albums"] == 1 and data["files"] == data["tracks"] * 2
    assert data["legacy"] == 0
    assert sum(r["bytes"] for r in data["groups"]["root"]) == data["bytes"]
    assert sum(r["count"] for r in data["groups"]["bitrate"]) == data["tracks"]
    assert data["groups"]["copies"][0]["count"] == data["tracks"]
    for rows in data["groups"].values():
        for row in rows:
            query = {"metric": row["metric"]}
            assert client.get("/api/library/tracks", params=query).json()["total"] == row["count"]
            assert len(client.post("/api/library/queue", json=query).json()["items"]) == row["count"]


def test_original_decade_and_reference_exclusion(client, settings, make_flac, tmp_path):
    ref = tmp_path / "references"
    settings.reference_roots = str(ref)
    tagged(make_flac, ref / "CD" / "01.flac")
    add(client, ref)
    assert not client.get("/api/library/statistics").json()["files"]
    tagged(make_flac, settings.export_flac / "First" / "01.flac", ORIGINALDATE="1987-01-03")
    tagged(make_flac, settings.export_flac / "Other" / "01.flac", album="Second")
    add(client, settings.export_flac)
    data = client.get("/api/library/statistics").json()
    assert data["files"] == data["tracks"] == 2
    assert {row["label"] for row in data["groups"]["original_decade"]} == {"1980", "?"}
    assert data["groups"]["decade"][0]["count"] == 2
    assert client.get("/api/library/tracks", params={"metric": "original_decade:?"}).json()["total"] == 1


def test_statistics_reuse_and_invalidation(client, settings, make_flac, monkeypatch):
    from test_library import refresh

    from flacflow.core import library_stats

    compute = library_stats.summary
    calls = []

    def counted(session):
        calls.append(1)
        return compute(session)

    monkeypatch.setattr(library_stats, "summary", counted)
    root = settings.export_flac
    path = root / "One" / "01.flac"
    tagged(make_flac, path, GENRE="Folk")
    folder = add(client, root)
    url = "/api/library/statistics"
    first = client.get(url).json()
    assert first["groups"]["genre"][0]["label"] == "Folk"
    assert client.get(url).json() == first and len(calls) == 1
    tagged(make_flac, path, GENRE="Jazz")
    refresh(client, folder)
    assert client.get(url).json()["groups"]["genre"][0]["label"] == "Jazz"
    assert client.delete(f"/api/library/folders/{folder}").is_success
    assert client.get(url).json()["files"] == 0
    assert len(calls) == 3
