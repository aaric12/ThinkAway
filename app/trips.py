from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request

from .accounts import require_user
from .db import query

router = APIRouter(prefix="/api/trips")


async def owned(app, uid, user):
    if not await query(
        app,
        "SELECT 1 FROM ta_trips WHERE thread_id=%s AND user_id=%s",
        (uid, user["id"]),
    ):
        raise HTTPException(404, "Trip not found.")


async def save_summary(app, uid, user, s, status):
    c = s.get("constraints", {})
    await query(
        app,
        """UPDATE ta_trips SET status=%s, destination=%s,start_date=%s,end_date=%s,updated_at=now()
        WHERE thread_id=%s AND user_id=%s""",
        (
            status,
            c.get("destination"),
            c.get("start_date"),
            c.get("end_date"),
            uid,
            user["id"],
        ),
    )


@router.get("")
async def trips(request: Request, user=Depends(require_user)):
    rows = await query(
        request.app,
        """SELECT thread_id,status,destination,start_date,end_date,created_at,updated_at
        FROM ta_trips WHERE user_id=%s AND status IN ('clarify','awaiting_approval','completed')
        ORDER BY created_at DESC""",
        (user["id"],),
        many=True,
    )
    return {"items": rows, "today": date.today()}


@router.delete("/{thread_id}")
async def delete(thread_id: UUID, request: Request, user=Depends(require_user)):
    app = request.app
    async with app.state.locks[thread_id.int % len(app.state.locks)]:
        deleted = await query(
            app,
            "DELETE FROM ta_trips WHERE thread_id=%s AND user_id=%s RETURNING thread_id",
            (thread_id, user["id"]),
        )
        if not deleted:
            raise HTTPException(404, "Trip not found.")
    # Never drop LangGraph records. Missing ownership denies every future read or resume.
    return {"deleted": True}
