from test_library import add, tagged


def test_credit_navigation_names_roles_and_parallel_artist_tags(client, settings, make_flac):
    root = settings.export_flac
    tagged(make_flac, root / "One" / "1.flac", ARTIST="Kazuma Jinnouchi, RADWIMPS",
           ARTIST_ORIGINAL="陣内一真, RADWIMPS", COMPOSER="Kazuma Jinnouchi")
    tagged(make_flac, root / "Two" / "1.flac", ARTIST="Earth, Wind & Fire",
           PRODUCER="Kazuma Jinnouchi", album="Another")
    tagged(make_flac, root / "Three" / "1.flac", ARTIST="陣内一真 (Kazuma Jinnouchi), RADWIMPS", album="Third")
    add(client, root)
    response = client.get("/api/library/artists/credit")
    assert response.is_success
    names = {row["value"]: row for row in response.json()["items"]}
    assert "Earth" not in names and "Earth, Wind & Fire" in names
    row = names["Kazuma Jinnouchi"]
    assert row["tracks"] == 3 and row["albums"] == 3
    assert row["roles"] == {"credit_main": 2, "credit_composer": 1, "credit_producer": 1}
    assert names["RADWIMPS"]["tracks"] == 2
    assert names["陣内一真"]["tracks"] == 2
    for field, count in (("credit", 3), ("credit_main", 2), ("credit_producer", 1)):
        drill = [field + ":" + row["key"]]
        assert client.get("/api/library/albums", params={"drill": drill}).json()["total"] == count
        assert len(client.post("/api/library/queue", json={"drill": drill}).json()["items"]) == count
