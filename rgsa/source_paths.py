"""Canonical source locations; the prepared and verified bytes remain immutable."""
from pathlib import Path

def sources(root):
    return Path(root).resolve().parent / 'sources'

def prepared(root):
    return sources(root) / 'graus'

def policy(root):
    return sources(root) / 'source_policy.json'

def external(root):
    return sources(root) / 'legislation' / 'external_catalog_v362_verified.json'

def verification(root):
    return sources(root) / 'verification'

def keyword_index(root):
    return sources(root) / 'keyword_index'

def historical(root):
    return sources(root) / 'historical'
