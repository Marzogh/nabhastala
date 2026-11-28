import hashlib

import pytest
import requests

from paa.compute import ephemeris


@pytest.mark.parametrize("primary_failure", ["dns", "checksum"])
def test_fetch_uses_verified_mirror(tmp_path, monkeypatch, primary_failure):
    kernel, catalogue = ephemeris.source_paths(tmp_path)
    primary, mirror = ephemeris.SOURCE_URLS[catalogue.name]
    known_bytes = b"catalogue fixture"
    digest = hashlib.sha256(known_bytes).hexdigest()
    monkeypatch.setattr(ephemeris, "HIPPARCOS_SHA256", digest)
    calls = []

    def download(url, destination, progress):
        calls.append(url)
        if url == primary and primary_failure == "dns":
            raise requests.ConnectionError("DNS failure")
        content = known_bytes if url == mirror else b"invalid catalogue or kernel fixture"
        destination.write_bytes(content)
        return hashlib.sha256(content).hexdigest()

    monkeypatch.setattr(ephemeris, "_download_source", download)
    assert ephemeris.fetch_sources(tmp_path, progress=lambda message: None) == (kernel, catalogue)
    assert calls == [ephemeris.SOURCE_URLS[kernel.name][0], primary, mirror]
    assert catalogue.read_bytes() == known_bytes

    calls.clear()
    ephemeris.fetch_sources(tmp_path, progress=lambda message: None)
    assert calls == []


def test_fetch_does_not_cache_a_bad_catalogue(tmp_path, monkeypatch):
    kernel, catalogue = ephemeris.source_paths(tmp_path)
    kernel.parent.mkdir()
    kernel.touch()

    def download(url, destination, progress):
        destination.write_bytes(b"not the Hipparcos catalogue")
        return hashlib.sha256(destination.read_bytes()).hexdigest()

    monkeypatch.setattr(ephemeris, "_download_source", download)
    with pytest.raises(RuntimeError, match="SHA-256 mismatch"):
        ephemeris.fetch_sources(tmp_path, progress=lambda message: None)

    assert not catalogue.exists()
    assert list(kernel.parent.iterdir()) == [kernel]
