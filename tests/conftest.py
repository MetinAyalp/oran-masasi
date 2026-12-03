import pytest

from app import espn


@pytest.fixture(autouse=True)
def no_espn(tmp_path, monkeypatch):
    """Testler gerçek ESPN'e gitmez; isteyen test kendi sahte yanıtını kurar."""
    monkeypatch.setattr(espn, "DIR", tmp_path / "espn")

    def offline(slug, dates):
        raise espn.EspnError("test: ağ yok")
    monkeypatch.setattr(espn, "_get", offline)
