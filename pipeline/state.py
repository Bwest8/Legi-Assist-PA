"""Content-keyed, atomic cache. No shared mutable state between workers."""
from pathlib import Path
from tempfile import NamedTemporaryFile
import hashlib
import json


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',',':')).encode()


def digest(value):
    return hashlib.sha256(encode(value)).hexdigest()


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        stream.write(data)
    Path(stream.name).replace(path)


class PipelineState:
    def __init__(self, directory):
        self.path = directory / 'cache'

    def read(self, code, stage, key):
        path = self.path / code / (stage+'.json')
        if path.exists():
            data = json.loads(path.read_bytes())
            if data['key'] == key:
                return data['value']
        return None

    def write(self, code, stage, key, value):
        atomic(self.path / code / (stage+'.json'),encode(dict(key=key,value=value)))
