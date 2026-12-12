from stardewsync.config import ServerConfig


def test_server_defaults_to_loopback_only():
    assert ServerConfig().host == "127.0.0.1"
