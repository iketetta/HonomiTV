"""録画とキャプチャの保存先を変更する E2E テスト。"""

from pathlib import Path

import httpx2 as httpx
import pytest

from app import config
from tests.conftest import CONFIG_PATH


async def test_server_settings__offline_storage(
    client: httpx.AsyncClient,
    admin_headers: dict[str, str],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    外付け HDD が未接続でも保存先を設定でき、再接続後は設定を変更しなくても警告が消える
    """

    settings_path = tmp_path / 'config.test.yaml'
    settings_path.write_bytes(CONFIG_PATH.read_bytes())
    monkeypatch.setattr(config, '_CONFIG_YAML_PATH', settings_path)
    settings = (await client.get('/api/settings/server')).json()
    settings['server']['port'] = 17239
    offline = tmp_path / 'external'
    settings['video']['recorded_folders'].append(str(offline))
    settings['capture']['upload_folders'].append(str(offline))
    response = await client.put('/api/settings/server', headers=admin_headers, json=settings)
    assert response.status_code == 204, response.text

    monkeypatch.setattr(config, '_CONFIG', None)
    saved = config.LoadConfig()
    assert saved.video.recorded_folders[-1] == offline
    assert saved.capture.upload_folders[-1] == offline

    url = '/api/settings/server/folder-warnings'
    other = tmp_path / 'NAS'
    folders = [*settings['video']['recorded_folders'], str(other), str(offline)]
    assert (await client.post(url, json=folders)).status_code == 401
    response = await client.post(url, headers=admin_headers, json=folders)
    assert response.status_code == 200
    warnings = response.json()
    assert set(warnings) == {str(offline), str(other)}
    assert warnings[str(offline)] == warnings[str(other)]
    offline.mkdir()
    response = await client.post(url, headers=admin_headers, json=folders)
    assert response.json() == {str(other): warnings[str(other)]}
    other.mkdir()
    response = await client.post(url, headers=admin_headers, json=folders)
    assert response.json() == {}
