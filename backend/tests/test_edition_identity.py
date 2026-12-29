from sqlmodel import Session, select
from test_library import add, index, refresh, tagged

from flacflow.core.editions import family_key, split_title
from flacflow.db.models import LibraryAlbum, LibraryTrack


def test_family_is_only_evidence():
    for label in ("Spectrum (Expanded Edition)", "Spectrum [Deluxe Edition]", "Spectrum - 2024 Remaster"):
        assert family_key("Aria Nova", label) == family_key("aria nova", "Spectrum")
    for title in ("Spectrum (2024)", "Spectrum (Live in Berlin)", "Spectrum - Side B", "(Deluxe Edition)"):
        assert split_title(title) == (title, "")
    assert family_key("other", "Spectrum") != family_key("Aria Nova", "Spectrum")


def test_refresh_keeps_distinct_copies_and_ids(client, settings, make_flac):
    root = settings.export_flac
    for i, label in enumerate(["Standard", "Standard", "Expanded Edition", "2024 Remaster"]):
        tagged(make_flac, root / str(i) / "01.flac", album="Spectrum", EDITION=label)
    folder = add(client, root)
    before = index(client)
    assert before["total"] == 4
    assert {a["edition_tag"] for a in before["items"]} == {"Standard", "Expanded Edition", "2024 Remaster"}
    with Session(client.app.state.engine) as session:
        assert len(set(session.exec(select(LibraryAlbum.family_key)))) == 1
        ids = set(session.exec(select(LibraryTrack.id)))
        for track in session.exec(select(LibraryTrack)):
            assert track.bit_depth
            track.header_revision = 2
        session.commit()
    assert refresh(client, folder)["status"] == "done"
    with Session(client.app.state.engine) as session:
        assert set(session.exec(select(LibraryTrack.id))) == ids
