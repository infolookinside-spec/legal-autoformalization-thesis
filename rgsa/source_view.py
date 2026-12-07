"""LLM-facing legislation: literal texts and legal use, no edition management.

Private dates, edition fingerprints and technical verification are preserved in
catalogue records, the execution journal and final source checks. Literal legal
wording, including dates occurring inside the actual text, is never rewritten.
"""
from __future__ import annotations
import legal_grounding
import temporal_resolution as temporal

PRIVATE_FIELDS=frozenset({
    'verification_status','verification_evidence','alignment_status','alignment_model_id',
    'historical_status','source_verification_queue','source_verification_receipt',
    'source_verification_receipt_sha256','source_fingerprint','source_sha256',
    'text_sha256','structure_sha256','raw_sha256','raw_file',
    'version_date','effective_date','reference_date','edition_group','edition_variant',
    'historical_family','historical_variant','temporal_resolution','legal_edition_note',
    'historical_definition_candidates','historical_anchor_source_ids',
    'valid_from','valid_to',
})


def disclose(value):
    if isinstance(value,dict):
        private=PRIVATE_FIELDS|({'version'} if 'document_id' in value else set())
        return {k:disclose(v) for k,v in value.items() if k not in private}
    if isinstance(value,list):return [disclose(v) for v in value]
    return value


def compact_sources(sources,aliases):
    records=disclose(legal_grounding.compact_sources(sources,aliases))
    for sid,original in sources.items():
        rec=records[aliases[sid]]
        rec.pop('version',None)
        if original.get('document_title') and not original.get('parent_ids'):
            rec['document_title']=original['document_title']
        if temporal.definition_only(original):
            rec['permitted_use']='DEFINITION_ONLY'
            links=temporal.anchors(original,sources)
            rec['definition_use']='INCORPORATED_DEFINITION' if links else 'TERMINOLOGY_CONTEXT_ONLY'
            if links:rec['applicability_source_ids']=[aliases[s] for s in links]
        elif temporal.active(original):
            rec['permitted_use']='NORMATIVE'
    return records
