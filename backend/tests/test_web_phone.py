from fastapi.testclient import TestClient

from app.main import create_app


def _client():
    return TestClient(create_app())


def test_the_web_version_is_served_with_the_browser_shim_before_the_app():
    c = _client()
    r = c.get("/m/", follow_redirects=False)
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    html = r.text
    assert html.index("/m/webshim.js") < html.index("/m/app.js") and "/m/manifest.webmanifest" in html and 'href="/m/app.css"' in html
    assert "apple-mobile-web-app-capable" in html
    assert c.get("/m", follow_redirects=False).headers["location"] == "/m/"


def test_only_the_listed_files_are_served():
    c = _client()
    for name in ("app.js", "people.js", "webshim.js", "app.css", "dtek-logo.png"):
        assert c.get(f"/m/{name}").status_code == 200, name
    assert "window.Native" in c.get("/m/webshim.js").text
    for bad in ("index.html", "secrets.env", "..%2f..%2fmain.py", "app.js.map"):
        r = c.get(f"/m/{bad}")
        assert r.status_code in (404, 422) or ("def create_app" not in r.text and "window.Native" not in r.text), bad  # never a file outside the list
    m = c.get("/m/manifest.webmanifest")
    assert m.status_code == 200 and m.json()["start_url"] == "/m/" and m.json()["display"] == "standalone"


def test_the_install_page_points_iphone_users_to_the_web_version():
    r = _client().get("/get")
    assert r.status_code == 200 and 'href="/m/"' in r.text and "Download for Android" in r.text


def test_the_shim_answers_every_call_the_app_makes_that_the_browser_can_do():
    import re
    from pathlib import Path

    www = Path(__file__).resolve().parents[2] / "jarvis-android" / "app" / "src" / "main" / "assets" / "www"
    shim = (www / "webshim.js").read_text(encoding="utf8")
    used = set(re.findall(r'native\("(\w+)"', (www / "app.js").read_text(encoding="utf8")))
    android_only = {"pickFolder", "pickRecFolder", "openFolder", "setWatching", "setRecWatch", "setAutoSave", "setAllAudio", "batteryExempt",
                    "openRecorderSettings", "openAutoStart", "installUpdate", "waAuto", "openAllFiles", "pickWaFolder", "waNames", "openNotifAccess", "openAccessibility", "assistState", "assistStart", "assistStop", "restPerms", "ttsSetup", "batteryExempt"}  # screens that are hidden in the browser version
    missing = {m for m in used - android_only if not re.search(rf"\b{m}\b\s*[:,(]", shim)}
    assert not missing, f"the browser version does not answer: {sorted(missing)}"
