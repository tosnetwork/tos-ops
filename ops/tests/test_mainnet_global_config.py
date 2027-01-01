"""The published main network global config is the file the running nodes use."""

import base64
import hashlib
import json
from pathlib import Path

FILE = Path(__file__).resolve().parent.parent / "network" / "global-config-mainnet.json"


def test_the_published_config_is_unchanged():
    data = FILE.read_bytes()
    assert hashlib.sha256(data).hexdigest() == (
        "44678f0a928ce0210f6405f0b80e897cb3b68cf9b638f9c8d380d0f338ebc7c5"
    )
    config = json.loads(data)
    zero = config["validator"]["zero_state"]
    assert base64.b64decode(zero["root_hash"]).hex() == (
        "2292b5300915fd0f09fe5ffd3377824b2ced7cea36ae73344dcd03163f53ced3"
    )
    assert base64.b64decode(zero["file_hash"]).hex() == (
        "4a710495e985f43cf95f2a53e1704fee908c0ade605fc79692062b878eb23b72"
    )
    assert len(config["dht"]["static_nodes"]["nodes"]) == 3
