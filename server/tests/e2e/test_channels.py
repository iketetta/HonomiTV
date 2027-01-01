"""チャンネル情報の更新と選局に使うチャンネル ID の E2E テスト。"""

import httpx2 as httpx
import pytest
from tortoise import transactions

from app.models.Channel import Channel
from tests.conftest import FAKE_EDCB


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
