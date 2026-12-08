"""Check receipt-bound implementation identities across the documented refactor."""
import hashlib
import json
from pathlib import Path

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def matches(root, filename, recorded):
    root = Path(root)
    actual = sha(root / filename)
    if actual == recorded:
        return True
    manifest = json.loads((root / 'refactor_bindings.json').read_text(encoding='utf-8'))
    binding = manifest.get(filename, {})
    return recorded == binding.get('historical_sha256') and actual == binding.get('refactored_sha256')
