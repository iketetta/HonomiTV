"""チャンネル情報の更新と選局に使うチャンネル ID の E2E テスト。"""

import httpx2 as httpx
import pytest
from tortoise import transactions

from app.config import Config
from app.models.Channel import Channel
from tests.conftest import FAKE_EDCB, FAKE_MIRAKURUN


async def test_update_channels__missing_epg_remocon_id(client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    EPG のリモコン番号が 0 でも、ChSet5.txt や同じネットワークの別サービスから番号を補完して選局できる
    """

    # Eテレ2は ChSet5.txt にリモコン番号があり、日テレ2・3は旧形式の ChSet5.txt で番号がない
    monkeypatch.setattr(FAKE_EDCB, 'chset5', (
        'Eテレ1\tNHK\t32737\t32737\t1032\t1\t0\t1\t1\t2\n'
        'Eテレ2\tNHK\t32737\t32737\t1033\t1\t0\t1\t1\t2\n'
        '日テレ1\tNTV\t32738\t32738\t1040\t1\t0\t1\t1\n'
        '日テレ2\tNTV\t32738\t32738\t1041\t1\t0\t1\t1\n'
        '日テレ3\tNTV\t32738\t32738\t1042\t1\t0\t1\t1\n'
    ).encode('cp932'))
    monkeypatch.setattr(FAKE_EDCB, 'services', [
        (32737, 1032, 0), (32737, 1033, 0),
        (32738, 1041, 0), (32738, 1042, 0), (32738, 1040, 4),
    ])

    async with transactions.in_transaction() as transaction:
        await Channel.updateFromEDCB()
        for display_channel_id, channel_id in [('gr022', 'NID32737-SID1033'), ('gr042', 'NID32738-SID1041'), ('gr043', 'NID32738-SID1042')]:
            response = await client.get(f'/api/channels/{display_channel_id}')
            assert response.status_code == 200, response.text
            assert response.json()['id'] == channel_id
        await transaction.rollback()


@pytest.mark.parametrize('backend', ['EDCB', 'Mirakurun'])
async def test_update_channels__conflicting_display_channel_id(
    client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
    backend: str,
) -> None:
    """
    更新中に別の放送局とチャンネル番号が重複しても、更新前のチャンネル ID で同じ放送局を選局できる
    """

    # NHK総合2と Eテレ2に同じ番号が割り当てられるよう、Eテレ2だけリモコン番号を 1 に変更する
    async with transactions.in_transaction() as transaction:
        monkeypatch.setattr(FAKE_EDCB, 'chset5', (
            'NHK総合1\tNHK\t32736\t32736\t1024\t1\t0\t1\t1\t1\n'
            'NHK総合2\tNHK\t32736\t32736\t1025\t1\t0\t1\t1\t1\n'
            'Eテレ1\tNHK\t32737\t32737\t1032\t1\t0\t1\t1\t2\n'
            'Eテレ2\tNHK\t32737\t32737\t1033\t1\t0\t1\t1\t2\n'
        ).encode('cp932'))
        await Channel.updateFromEDCB()
        monkeypatch.setattr(Config().general, 'backend', backend)
        if backend == 'EDCB':
            monkeypatch.setattr(FAKE_EDCB, 'services', [(32737, 1033, 1)])
        else:
            monkeypatch.setattr(FAKE_MIRAKURUN, 'SERVICES', [
                *FAKE_MIRAKURUN.SERVICES,
                {'networkId': 32737, 'serviceId': 1032, 'name': 'Eテレ1', 'type': 1, 'remoteControlKeyId': 2},
                {'networkId': 32737, 'serviceId': 1033, 'name': 'Eテレ2', 'type': 1, 'remoteControlKeyId': 1},
            ])

        await Channel.update()
        response = await client.get('/api/channels/gr022')
        assert response.status_code == 200, response.text
        assert response.json()['id'] == 'NID32737-SID1033'
        await transaction.rollback()


async def test_update_channels__recording_only_channel_uses_previous_number(client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    録画専用チャンネルが使っていた番号を視聴可能なチャンネルに割り当て、録画専用チャンネルには枝番を付ける
    """

    async with transactions.in_transaction() as transaction:
        await Channel.create(
            id='NID32737-SID1032', network_id=32737, service_id=1032, type='GR', name='Eテレ1',
            remocon_id=2, channel_number='021', display_channel_id='gr021',
            is_watchable=False, is_subchannel=False, is_radiochannel=False,
        )
        monkeypatch.setattr(FAKE_MIRAKURUN, 'SERVICES', [
            {**service, 'remoteControlKeyId': 2} if service['type'] == 1 and service['networkId'] == 32736 else service
            for service in FAKE_MIRAKURUN.SERVICES
        ])
        await Channel.updateFromMirakurun()
        response = await client.get('/api/channels/gr021')
        assert response.status_code == 200, response.text
        assert response.json()['id'] == 'NID32736-SID1024'
        assert await Channel.get(id='NID32737-SID1032').values_list('display_channel_id', flat=True) == 'gr021-1'
        await transaction.rollback()
