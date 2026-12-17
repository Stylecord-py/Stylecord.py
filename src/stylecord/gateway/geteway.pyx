from picows cimport (
                    WSListener, WSTransport, 
                    WSUpgradeResponse, WSUpgradeRequest,
                    WSAutoPingStrategy
                    )

cdef class PicowsCoreClient(WSListener):
    cdef WSTransport _transport
    cdef WSUpgradeRequest request
    cdef WSUpgradeResponse response

    async def open(self, str url):
        self.request, self.response = await ws_connect(
            ws_listener_factory=lambda: self,
            url=url,
            enable_auto_ping=True,
            enable_auto_pong=True,
            auto_ping_strategy=WSAutoPingStrategy.PING_PERIODICALLY,
            auto_ping_idle_timeout=10,
            auto_ping_reply_timeout=10,
            read_buffer_init_size=65536,
            use_aiofastnet=True,
            websocket_handshake_timeout=5
        )

class DiscordWebSocket(PicowsCoreClient):
    cdef object _shard
    cdef object _client

    GETEWAY_ECODING = "encoding=json"
    
    def __init__(self, object client, object shard):
        super().__init__()

        self._client = client
        self._shard = shard

    #===| DISCORD FUNCTIONS |===#
    """
    DISCORD FUNCTIONS ─
    'Connection'
    """
    async def 