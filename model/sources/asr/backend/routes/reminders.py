from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException, Request, Response, status

from backend.models import Reminder, ReminderCreate, ReminderUpdate


router = APIRouter()


def _notify(request: Request) -> None:
    machine = getattr(request.app.state, "voice_machine", None)
    if machine is not None:
        machine.reload_reminders()


@router.get("/api/reminders", response_model=list[Reminder])
def list_reminders(request: Request):
    return request.app.state.reminder_store.load()


@router.post("/api/reminders", response_model=Reminder, status_code=201)
def create_reminder(item: ReminderCreate, request: Request):
    record = {"id": f"rem_{uuid.uuid4().hex[:8]}", **item.model_dump()}
    request.app.state.reminder_store.mutate(lambda records: records.append(record))
    _notify(request)
    return record


@router.put("/api/reminders/{reminder_id}", response_model=Reminder)
def update_reminder(reminder_id: str, item: ReminderUpdate, request: Request):
    def operation(records):
        for index, record in enumerate(records):
            if record.get("id") == reminder_id:
                records[index] = {**record, **item.model_dump(exclude_none=True)}
                return records[index]
        raise HTTPException(status_code=404, detail="提醒不存在")

    result = request.app.state.reminder_store.mutate(operation)
    _notify(request)
    return result


@router.delete("/api/reminders/{reminder_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_reminder(reminder_id: str, request: Request):
    def operation(records):
        for index, record in enumerate(records):
            if record.get("id") == reminder_id:
                records.pop(index)
                return None
        raise HTTPException(status_code=404, detail="提醒不存在")

    request.app.state.reminder_store.mutate(operation)
    _notify(request)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
