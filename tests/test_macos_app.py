"""Escanor.app: built once, rebuilt only when the launcher changes (macOS forgets grants on a new signature)."""
from escanor import config
from escanor.doctor import WARN, _desktop_permissions
from escanor.macos import app, permissions


def test_install_builds_signs_and_skips_rebuild_when_unchanged(monkeypatch, tmp_path):
    monkeypatch.setenv("ESCANOR_APP", str(tmp_path / "Escanor.app"))
    monkeypatch.setattr(app.shutil, "which", lambda name: "/usr/bin/clang")
    ran = []

    def run(command, check=False):
        ran.append(command[0])
        if command[0] == "clang":
            out = command[command.index("-o") + 1]
            open(out, "wb").write(b"binary")
    assert "Built" in app.install(run=run)
    assert ran == ["clang", "codesign"]
    assert (tmp_path / "Escanor.app" / "Contents" / "Info.plist").exists()
    assert app.launch_file().read_text().split("\n")[1:4] == ["-m", "escanor", "menubar"]
    ran.clear()
    assert "up to date" in app.install(run=run) and ran == []       # same launcher: no new signature


def test_doctor_and_status_without_the_app_say_how_to_install():
    assert permissions.app_status() == {}
    check = _desktop_permissions(config.load_settings())[0]
    assert check.status == WARN and "escanor app install" in check.detail
