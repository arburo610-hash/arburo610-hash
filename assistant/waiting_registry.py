"""Customer waiting events, separate from formal pauses. No I/O."""
from dataclasses import dataclass, replace
from datetime import date
from waiting_periods import waiting_days, eligible_days, union_days

@dataclass(frozen=True)
class WaitingEvent:
    event_id: str
    stage: int
    material: str
    sent: date
    source: str
    response: date | None = None
    resumed: date | None = None
    blocks_stage: bool | None = None
    contract_excludes: bool | None = None
    contract_basis: str = ""

    def validate(self, today: date):
        if not self.event_id.strip() or self.stage not in (1, 2, 3):
            raise ValueError("Invalid waiting ID or stage")
        if not self.material.strip() or not self.source.strip():
            raise ValueError("Material and source required")
        if not isinstance(self.sent, date) or self.sent > today:
            raise ValueError("Invalid delivery date")
        for value in (self.response, self.resumed):
            if value is not None and not self.sent <= value <= today:
                raise ValueError("Invalid event date")
        if self.contract_excludes is True and not self.contract_basis.strip():
            raise ValueError("Contract basis required")
        return self

    @property
    def status(self):
        if self.resumed is not None:
            return "resumed"
        if self.response is not None:
            return "response_received"
        return "waiting"

def register(records, event, today):
    event.validate(today)
    for old in records:
        if old.event_id == event.event_id or (
            old.stage == event.stage and
            old.material.strip().casefold() == event.material.strip().casefold()
            and (old.sent == event.sent or old.status == "waiting")
        ):
            raise ValueError("Duplicate waiting event")
    return (*records, event)

def revise(records, expected, updated, today):
    """Reject stale previews; retain the identity and delivery history."""
    updated.validate(today)
    if (expected.event_id, expected.stage, expected.material, expected.sent, expected.source) != (
        updated.event_id, updated.stage, updated.material, updated.sent, updated.source
    ):
        raise ValueError("Event identity cannot change")
    matches = [i for i, record in enumerate(records) if record.event_id == expected.event_id]
    if len(matches) != 1 or records[matches[0]] != expected:
        raise ValueError("Stale waiting preview")
    for field in ("response", "resumed"):
        if getattr(expected, field) is not None and getattr(expected, field) != getattr(updated, field):
            raise ValueError("Historical dates require separate correction")
    return tuple(updated if i == matches[0] else item for i, item in enumerate(records))

def stage_exclusions(records, stage, working_days, today):
    """Only confirmed blocking and contract-excludable events affect forecast.
    Calendar completeness must be checked by the caller before calculation.
    """
    days = set(working_days)
    periods = []
    for event in records:
        if event.stage != stage:
            continue
        event.validate(today)
        periods.append(eligible_days(event.sent, event.resumed, days,
            blocks_stage=event.blocks_stage, contract_excludes=event.contract_excludes,
            today=today))
    return union_days(periods)
