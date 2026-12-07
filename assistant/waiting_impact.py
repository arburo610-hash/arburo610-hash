"""Read-only preparation of a separately confirmed waiting impact."""
from dataclasses import replace
from waiting_registry import revise

def prepare_impact(current, event_id, expected_version, *, blocks_stage,
                   contract_excludes, contract_basis, evidence, today):
    if type(blocks_stage) is not bool or type(contract_excludes) is not bool:
        raise ValueError("Both impact decisions must be explicit")
    if not isinstance(evidence, str) or not evidence.strip():
        raise ValueError("Evidence required")
    if not isinstance(contract_basis, str):
        raise ValueError("Invalid contract basis")
    if contract_excludes and not contract_basis.strip():
        raise ValueError("Contract basis required")
    old = current.get(event_id)
    if not old or old[0] != expected_version:
        raise ValueError("Stale waiting preview")
    event = old[1]
    updated = replace(event, blocks_stage=blocks_stage,
                      contract_excludes=contract_excludes,
                      contract_basis=contract_basis.strip())
    if updated == event:
        raise ValueError("No impact change")
    revise(tuple(v[1] for v in current.values()),event,updated,today)
    return expected_version, updated
