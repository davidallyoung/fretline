"""Read selected deflated ZIP entries using the bundled byte ranges and hashes."""
from hashlib import sha256
from urllib.request import Request, urlopen
import zlib


def acquire(path, entry, url, download):
    if not path.exists() and download:
        start, length = entry["offset"], entry["length"]
        request = Request(url, headers={"Range": f"bytes={start}-{start+length-1}"})
        with urlopen(request, timeout=120) as response:
            if response.status != 206:
                raise ValueError("Byte ranges unavailable, supply extracted recordings locally")
            compressed = response.read(length)
        audio = zlib.decompressobj(-15).decompress(compressed, entry["size"] + 1)
        if sha256(audio).hexdigest() != entry["sha256"]:
            raise ValueError(f"SHA-256 mismatch for {path.name}")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(audio)
    elif sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
        raise ValueError(f"SHA-256 mismatch for {path.name}")
