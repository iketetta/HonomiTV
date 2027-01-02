
import socketserver
import struct
import threading


class MockEDCB:
    """
    テストで放送バックエンドの代わりに使用する、EDCB (EpgTimerSrv) のチャンネル情報・番組情報の取得に応答する TCP サーバー
    番組情報の更新処理を、実際の EDCB を使う場合と同じ通信処理とレスポンスの解析処理を経由して実行できるようにする
    """

    # EpgTimerSrv の CtrlCmd のコマンド番号とレスポンスコード (app/utils/edcb/CtrlCmdUtil.py と同じ値)
    CMD_SUCCESS = 1
    CMD_ERR = 0
    CMD_EPG_SRV_ENUM_SERVICE = 1021
    CMD_EPG_SRV_ENUM_PG_INFO_EX = 1029
    CMD_EPG_SRV_FILE_COPY = 1060


    def __init__(self) -> None:
        """
        空いているポートで TCP サーバーを作成する (リクエストの受け付けは start() で開始する)
        """

        mock = self

        class Handler(socketserver.StreamRequestHandler):
            """
            CtrlCmd のリクエストを1件読み込み、コマンドに対応するレスポンスを返すハンドラー
            """

            def handle(self) -> None:
                # 先頭の8バイト (コマンド番号と本体のサイズ) に続いてリクエスト本体を読み込む
                ## 引数で指定されたチャンネルや期間に関わらず、保存済みのレスポンスをそのまま返す
                cmd, size = struct.unpack('<ii', self.rfile.read(8))
                request = self.rfile.read(size)

                # 番組情報一覧の取得コマンドには、保存済みのレスポンスの本体をそのまま返す
                if cmd == MockEDCB.CMD_EPG_SRV_ENUM_PG_INFO_EX:
                    mock.programs_requested.set()
                    response = mock.programs
                elif cmd == MockEDCB.CMD_EPG_SRV_FILE_COPY and request[4:] == 'ChSet5.txt\0'.encode('utf-16-le'):
                    response = mock.chset5
                elif cmd == MockEDCB.CMD_EPG_SRV_ENUM_SERVICE:
                    # サービス名などの文字列4項目は空にし、チャンネルの更新に使う ID とリモコン番号を返す
                    empty_string = struct.pack('<IH', 6, 0)
                    services = bytearray()
                    for onid, sid, remocon_id in mock.services:
                        service = struct.pack('<HHHBB', onid, onid, sid, 1, 0) + empty_string * 4 + bytes([remocon_id])
                        services += struct.pack('<I', len(service) + 4) + service
                    response = struct.pack('<ii', len(services) + 8, len(mock.services)) + services
                else:
                    self.wfile.write(struct.pack('<ii', MockEDCB.CMD_ERR, 0))
                    return
                self.wfile.write(struct.pack('<ii', MockEDCB.CMD_SUCCESS, len(response)) + response)

        # TCP サーバーのインスタンス
        ## ポート 0 を指定して、OS に空いているポートを選ばせる
        self.server = socketserver.ThreadingTCPServer(('127.0.0.1', 0), Handler)
        self.server.daemon_threads = True

        # リクエストを受け付けるスレッド (start() で作成し、stop() で終了を待つ)
        self.thread: threading.Thread | None = None

        # 番組情報一覧の取得コマンドに返すレスポンスの本体 (CtrlCmdUtil が受け取るバイト列)
        ## テスト側で tests/fixtures/programs/ の edcb-programs.bin の内容を設定する
        self.programs: bytes = struct.pack('<ii', 8, 0)

        # 地デジの ChSet5.txt と EPG 由来のサービス一覧 (ネットワーク ID・サービス ID・リモコン番号)
        self.chset5: bytes = b''
        self.services: list[tuple[int, int, int]] = []

        # 番組情報一覧の取得コマンドを受け付けたときにセットするイベント
        ## 別プロセスで実行される番組情報の更新処理が、番組情報の取得まで到達したことをテスト側で検知するために使う
        self.programs_requested = threading.Event()


    @property
    def url(self) -> str:
        """
        config.test.yaml の edcb_url に設定する URL
        """
        host, port = self.server.server_address[:2]
        return f'tcp://{host!s}:{port}/'


    def start(self) -> None:
        """
        別スレッドでリクエストの受け付けを開始する
        """
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()


    def stop(self) -> None:
        """
        リクエストの受け付けを停止し、スレッドの終了を待機する
        """
        # shutdown() は serve_forever() の終了を待機するため、受け付けを開始済みの場合のみ呼び出す
        ## テストの準備中に失敗した場合は、start() を呼び出す前にここに到達する
        if self.thread is not None:
            self.server.shutdown()
            self.thread.join()
            self.thread = None
        self.server.server_close()
