"""Phase 20b: backend message codes (DESIGN 15.3, 15.5)."""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
from pathlib import Path

from flacflow.i18n import (
    Msg,
    detail,
    localize,
    parse_accept_language,
    render,
    resolve_lang,
)
from flacflow.i18n.en import EN
from flacflow.i18n.it import IT

BACKEND = Path(__file__).resolve().parents[1]
PKG = BACKEND / "flacflow"
FRONT = BACKEND.parent / "frontend" / "src" / "i18n"
PH = re.compile(r"\{(\w+)\}")


def _forms(v):
    return [v] if isinstance(v, str) else list(v.values())


def _ph(v) -> set[str]:
    return {m for s in _forms(v) for m in PH.findall(s)}


def test_catalogs_have_the_same_keys_and_placeholders():
    assert set(IT) == set(EN), sorted(set(IT) ^ set(EN))
    for k in IT:
        assert _ph(IT[k]) == _ph(EN[k]), k
        assert isinstance(IT[k], str) == isinstance(EN[k], str), k
        if not isinstance(IT[k], str):
            assert set(IT[k]) == set(EN[k]) >= {"one", "other"}, k


def test_no_duplicate_keys_in_catalog_files():
    for name in ("it.py", "en.py"):
        tree = ast.parse((PKG / "i18n" / name).read_text())
        d = next(n.value for n in ast.walk(tree) if isinstance(n, ast.AnnAssign))
        keys = [k.value for k in d.keys]
        assert len(keys) == len(set(keys)), name


def _used_codes() -> set[str]:
    out: set[str] = set()
    for p in PKG.rglob("*.py"):
        if "i18n" in p.parts:
            continue
        for m in re.finditer(r'(?:Msg|fail)\(\s*(?:\d+,\s*)?"([a-z0-9_.]+)"', p.read_text()):
            out.add(m.group(1))
    return out


def test_every_code_used_in_the_code_exists():
    assert sorted(c for c in _used_codes() if c not in IT) == []


def _frontend_codes(name: str) -> set[str]:
    text = (FRONT / name).read_text()
    return set(re.findall(r'^\s+"be\.([^"]+)":', text, re.M))


def test_frontend_renders_the_same_codes_as_the_backend():
    backend = set(IT) - {"join", "raw"}
    assert _frontend_codes("it.ts") == backend
    assert _frontend_codes("en.ts") == backend
    r = subprocess.run(
        [sys.executable, str(BACKEND / "scripts" / "sync_frontend_messages.py"), "--check"],
        cwd=BACKEND, capture_output=True, text=True,
    )
    assert r.returncode == 0, r.stdout + r.stderr


def test_rendering_in_both_languages_and_plurals():
    m = Msg("plan.missing_tag", var="track")
    assert render(m, "it") == "Tag obbligatorio mancante per il template: {track}"
    assert render(m, "en") == "Required tag missing for the template: {track}"
    assert render(Msg("notify.n_errors", n=1), "en") == "1 error"
    assert render(Msg("notify.n_errors", n=3), "it") == "3 errori"
    nested = Msg("dest.nested", inner="FLAC", inner_path="/a/b", outer=Msg("dest.flac_lite"), outer_path="/a")
    assert "Reduced FLAC" in render(nested, "en") and "FLAC ridotto" in render(nested, "it")
    assert render("testo già scritto") == "testo già scritto"  # legacy rows are shown as is
    assert render(Msg("no.such.code")) == "no.such.code"


def test_language_resolution_order():
    assert resolve_lang("en", "it", "it") == "en"
    assert resolve_lang(None, "en", "it") == "en"
    assert resolve_lang(None, None, "fr,en-GB;q=0.8,it;q=0.9") == "it"
    assert parse_accept_language("fr,en;q=0.5") == "en"
    assert resolve_lang(None, None, None) == "it"
    assert resolve_lang("xx", None, "en") == "en"


def test_localize_and_detail():
    d = detail(Msg("history.nothing_undo"), "en", extra=1)
    assert d == {"code": "history.nothing_undo", "params": {}, "message": "Nothing to undo", "extra": 1}
    out = localize({"a": [Msg("history.nothing_redo")]}, "en")
    assert out["a"][0]["message"] == "Nothing to redo"


def test_api_errors_follow_the_request_language(client):
    r = client.get("/api/albums", headers={"X-FlacFlow-Lang": "en"})
    body = r.json(raw=True)["detail"]
    assert r.status_code == 404 and body["code"] == "workspace.none" and body["message"] == "No workspace open"
    r = client.get("/api/albums", headers={"Accept-Language": "it"})
    assert r.json(raw=True)["detail"]["message"] == "Nessun workspace aperto"
    r = client.get("/api/albums?lang=en")
    assert r.json(raw=True)["detail"]["message"] == "No workspace open"


def test_unexported_changes_code_is_kept(client):
    assert "unexported_changes" in IT
    assert detail(Msg("unexported_changes"), tracks=2, albums=1)["code"] == "unexported_changes"


def test_downloaded_file_names_are_neutral():
    for p in (PKG / "api").glob("*.py"):
        for name in re.findall(r'filename="?([^"\'}]+)', p.read_text()):
            assert not re.search(r"verifica|struttura|confronto", name), (p.name, name)


# ------------------------------------------------------------ static check: no wording outside the catalogs

_WORDS = re.compile(
    r"[àèéìòù]|\b(non|il|la|le|gli|di|del|della|per|con|che|una|nel|nella|sono|già|più|può|devono|deve|manca|mancante|"
    r"cartella|traccia|tracce|errore|troppo|esiste|trovato|trovata|impossibile|the|is|are|not|no|found|cannot|must|"
    r"invalid|missing|already|unknown|empty|required|failed)\b",
    re.I,
)
# technical / code-like values that are allowed inside HTTPException(...) and raise sites
_ALLOW = {"ops or pictures required"}


def _literal_args(call: ast.Call) -> list[str]:
    out = []
    for a in [*call.args, *(k.value for k in call.keywords)]:
        for n in ast.walk(a):
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                out.append(n.value)
    return out


def test_no_wording_in_exception_raise_sites():
    bad = []
    for p in PKG.rglob("*.py"):
        if "i18n" in p.parts or "migrations" in p.parts:
            continue
        tree = ast.parse(p.read_text())
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call)):
                continue
            call = node.exc
            name = getattr(call.func, "id", getattr(call.func, "attr", ""))
            if name in ("fail", "Msg"):
                continue
            for s in _literal_args(call):
                if " " in s.strip() and _WORDS.search(s) and s not in _ALLOW:
                    bad.append(f"{p.relative_to(PKG)}:{node.lineno}: {s[:60]!r}")
            # HTTPException(status, "text")
    assert bad == [], "\n".join(bad)


def test_no_plain_text_in_http_exception_details():
    bad = []
    for p in (PKG / "api").glob("*.py"):
        tree = ast.parse(p.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "HTTPException" and len(node.args) > 1:
                a = node.args[1]
                if isinstance(a, ast.Constant | ast.JoinedStr):
                    bad.append(f"{p.name}:{node.lineno}")
    assert bad == [], bad


def test_old_rows_with_plain_text_still_display(client):
    from sqlmodel import Session

    from flacflow.db.models import Changeset, Workspace

    with Session(client.app.state.engine) as s:
        ws = Workspace(root_rel="", name="w")
        s.add(ws)
        s.commit()
        s.add(Changeset(workspace_id=ws.id, seq=1, label="Testo vecchio"))
        s.add(Changeset(workspace_id=ws.id, seq=2, label=Msg("label.edit_cells")))
        s.commit()
        rows = s.exec(__import__("sqlmodel").select(Changeset).order_by(Changeset.seq)).all()
    assert rows[0].label == "Testo vecchio" and rows[1].label == Msg("label.edit_cells")
    assert json.loads(json.dumps(localize(rows[1].label, "en")))["message"] == "Edit cells"
