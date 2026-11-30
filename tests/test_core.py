import csv
import shutil
import zipfile
from datetime import date

from conftest import FAKE


def names(result):
    return {p["name"] for p in result["results"]}


def test_settings_filled_from_own_export(con):
    from nb.config import load_settings

    me = load_settings()["me"]
    assert me["name"] == "Alex Sample"
    assert me["current_employer"] == "Northwind Health"
    assert me["schools"] == ["Lakeside State University"]
    assert me["past_employers"] == ["Bluebird Analytics"]
    assert me["url"].endswith("/in/nb-example-alex-sample")


def test_who_do_i_know_at_google(con):
    from nb.search.engine import search

    assert names(search(con, "who do I know at Google")) == {"Maya Chen", "Omar Haddad", "Priya Raman"}


def test_people_at_amazon_i_talked_to(con):
    from nb.search.engine import search

    assert names(search(con, "everyone at Amazon I've actually talked to")) == {"Daniel Okafor"}


def test_referral_asks_with_no_reply(con):
    from nb.search.engine import search

    assert names(search(con, "people I asked for a referral who never replied")) == {"Lena Fischer"}


def test_messaged_me_first_never_replied(con):
    from nb.search.engine import search

    assert names(search(con, "people who messaged me first but I never replied")) == {"Marcus Lee"}


def test_colleagues_come_from_settings(con):
    rows = {r[0] for r in con.execute("SELECT full_name FROM people WHERE is_colleague = 1")}
    assert rows == {"Emma Johansson", "Ben Carter"}


def test_draft_uses_your_own_profile(con):
    from nb.drafts import draft_note

    pid = con.execute("SELECT id FROM people WHERE full_name = 'Omar Haddad'").fetchone()[0]
    text = draft_note(con, pid, "intro")["draft"]
    assert "Alex" in text and "Northwind Health" in text


def test_api_status_and_search(con):
    from fastapi.testclient import TestClient

    from nb.api import app

    client = TestClient(app, base_url="http://127.0.0.1")
    status = client.get("/api/status").json()
    assert status["ready"] and status["people"] == 31 and status["missing_company_fields"] is False
    r = client.post("/api/search", json={"query": "recruiters at big tech"}).json()
    assert names(r) == {"Priya Raman", "Marcus Lee"}


def test_export_without_companies_and_titles(tmp_path, monkeypatch):
    """Exports made after Dec 20, 2026 may leave out Email, Company and Position. Name search and warmth must still work."""
    import nb.config
    import nb.db
    from nb.db import connect, get_meta
    from nb.ingest import run
    from nb.search.engine import search

    export = tmp_path / "Basic_LinkedInDataExport_01-05-2027"
    shutil.copytree(FAKE, export)
    path = export / "Connections.csv"
    lines = path.read_text().splitlines(keepends=True)
    start = next(i for i, line in enumerate(lines) if line.startswith("First Name,"))
    rows = list(csv.DictReader(lines[start:]))
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["First Name", "Last Name", "URL", "Connected On"])
        for r in rows:
            w.writerow([r["First Name"], r["Last Name"], r["URL"], r["Connected On"]])

    monkeypatch.setattr(nb.db, "DB_PATH", tmp_path / "new.db")
    monkeypatch.setattr(nb.config, "SETTINGS_PATH", tmp_path / "settings.json")
    run(export, verbose=False)
    con = connect()
    assert get_meta(con, "missing_company_fields") == "1"
    result = search(con, "Maya")
    assert names(result) == {"Maya Chen"}
    assert result["results"][0]["warmth"] > 0


def test_zip_export_is_found_and_unzipped(tmp_path):
    from nb.config import find_exports

    exports = tmp_path / "exports"
    exports.mkdir()
    with zipfile.ZipFile(exports / "Complete_LinkedInDataExport_01-15-2027.zip", "w") as zf:
        for f in FAKE.rglob("*.csv"):
            zf.write(f, f.relative_to(FAKE))
    (exports / "holiday-photos.zip").write_bytes(b"not an export")
    found = find_exports(exports)
    assert len(found) == 1
    day, folder = found[0]
    assert day == date(2027, 1, 15)
    assert (folder / "Connections.csv").exists()


def test_server_only_listens_on_this_computer():
    import start

    assert start.HOST == "127.0.0.1"


def test_requests_from_other_hosts_are_refused(con):
    from fastapi.testclient import TestClient

    from nb.api import app

    assert TestClient(app, base_url="http://evil.example").get("/api/status").status_code == 400


def test_empty_app_does_not_crash(tmp_path, monkeypatch):
    import nb.db
    from nb.db import connect
    from nb.search.engine import search

    monkeypatch.setattr(nb.db, "DB_PATH", tmp_path / "empty.db")
    assert search(connect(), "recruiters at big tech")["total"] == 0
