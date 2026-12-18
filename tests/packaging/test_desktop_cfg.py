import pytest

from pyweber.packaging.desktop_cfg import (
    read_desktop_config,
    seal_config,
    unseal_config,
    write_sealed_config,
)


def test_seal_roundtrip_is_not_plaintext(tmp_path):
    payload = {'name': 'Demo', 'nav_chrome': 'bar', 'version': '1.0.0'}
    blob = seal_config(payload)
    assert blob.startswith(b'PWB1')
    assert b'nav_chrome' not in blob
    assert unseal_config(blob) == payload
    write_sealed_config(tmp_path / 'desktop.pwb', payload)
    assert read_desktop_config(tmp_path)['nav_chrome'] == 'bar'


def test_seal_rejects_tampering():
    blob = bytearray(seal_config({'name': 'Demo', 'version': '1.0.0'}))
    blob[-1] ^= 0xFF
    with pytest.raises(ValueError):
        unseal_config(bytes(blob))
    with pytest.raises(ValueError):
        unseal_config(b'not-a-config')


def test_legacy_json_still_loads(tmp_path):
    (tmp_path / 'desktop.json').write_text('{"name": "Legacy"}', encoding='utf-8')
    assert read_desktop_config(tmp_path)['name'] == 'Legacy'
    (tmp_path / 'desktop.json').write_text('{', encoding='utf-8')
    assert read_desktop_config(tmp_path) == {}
    (tmp_path / 'desktop.json').write_text('[]', encoding='utf-8')
    assert read_desktop_config(tmp_path) == {}
