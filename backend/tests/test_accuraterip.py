import struct

import pytest

from flacflow.core import accuraterip as ar


@pytest.mark.parametrize(("first", "last", "v1", "v2"), [
    (False, False, 0x9C7507A0, 0xA0BDCF3A),
    (True, False, 0xD19FF178, 0xD5A6F23E),
    (False, True, 0xDA32F80C, 0xDCA41FFF),
    (True, True, 0x0F5DE1E4, 0x118D4303),
])
def test_checksums_match_reference_arithmetic_with_unsigned_overflow(first, last, v1, v2):
    # Fixed independent scalar reference vectors from the operator's published calculation.
    raw = b"".join(struct.pack("<I", (i * 127 + 0xFF81FF01) & 0xFFFFFFFF) for i in range(1, 12001))
    assert ar.checksums(iter((raw[:16000], raw[16000:])), 12000, first, last) == (v1, v2)


def test_toc_matches_known_disc_id_and_requires_cd_sector_alignment():
    disc = ar.disc_id([22365 * 588, 17250 * 588])
    assert disc.filename == "dBAR-002-0000f21c-00027ef8-05021002.bin"
    with pytest.raises(ar.AccurateRipError):
        ar.disc_id([588, 589])


def test_dbar_validation_and_matches_require_one_complete_record_and_version():
    disc = ar.Disc(2, 0xF21C, 0x27EF8, 0x05021002)

    def record(a, b):
        return struct.pack("<BIIIBIIBII", 2, disc.id1, disc.id2, disc.cddb, 3, a, 17, 7, b, 0)

    checks = [(10, 11), (20, 21)]
    assert ar.match(checks, ar.read_dbar(record(11, 21), disc)) == (2, [3, 7])
    assert ar.match(checks, ar.read_dbar(record(10, 20), disc)) == (1, [3, 7])
    assert ar.match(checks, ar.read_dbar(record(10, 30) + record(40, 20), disc))[0] is None
    assert ar.match(checks, ar.read_dbar(record(11, 20), disc))[0] is None
    assert ar.match([(0, 0), (0, 0)], ar.read_dbar(record(0, 0), disc))[0] is None
    with pytest.raises(ar.AccurateRipError):
        ar.read_dbar(record(11, 21)[:-1], disc)
    with pytest.raises(ar.AccurateRipError):
        ar.read_dbar(record(11, 21), ar.Disc(2, 1, 2, 3))


def test_accuraterip_requires_explicit_opt_in(client):
    settings = "/api/settings/general"
    endpoint = "/api/albums/1/accuraterip"

    def assert_disabled():
        assert client.get(settings).json()["accuraterip_enabled"] is False
        for response in (client.get(endpoint), client.post(endpoint, content=b"invalid")):
            assert response.status_code == 403
            assert "AccurateRip" in response.json()["detail"]

    assert_disabled()
    assert client.put(settings, json={"accuraterip_enabled": "true"}).status_code == 422
    assert_disabled()
    assert client.put(settings, json={"accuraterip_enabled": True}).json()["accuraterip_enabled"] is True
    assert client.put(settings, json={"auto_analyze": True}).json()["accuraterip_enabled"] is True
    assert "accuraterip_enabled" not in client.get("/api/settings/file").json()["general"]
    assert client.put(settings, json={"accuraterip_enabled": False}).is_success
    assert_disabled()
    document = client.get("/api/settings/file").json()
    document["general"]["accuraterip_enabled"] = True
    assert client.post("/api/settings/file/import", json={"document": document, "mode": "merge"}).is_success
    assert_disabled()
