"""The waiter's side of the phone app (everything under /api/app/restaurant): the menu Excel, tables and orders, voice in, bill out."""
from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from ..services import restaurant as rs
from ..services.rate_limit import RateLimiter
from .app_routes import User

router = APIRouter(prefix="/api/app/restaurant", tags=["phone-app-restaurant"])
_listen = RateLimiter(max_requests=40, window_seconds=60)  # pieces of speech per minute per restaurant: a busy table talks in short bursts
MAX_MENU, MAX_AUDIO = 5 * 1024 * 1024, 4 * 1024 * 1024
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class Profile(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    tagline: str | None = Field(default=None, max_length=120)
    address: str | None = Field(default=None, max_length=120)
    phone: str | None = Field(default=None, max_length=40)
    gstin: str | None = Field(default=None, max_length=40)
    footer: str | None = Field(default=None, max_length=120)
    gst_percent: float | None = Field(default=None, ge=0, le=40)
    paper: int | None = None
    auto_print: bool | None = None
    tax_label: str | None = Field(default=None, max_length=20)
    currency: str | None = Field(default=None, max_length=6)
    date_format: str | None = Field(default=None, max_length=3)


class Say(BaseModel):
    text: str = Field(min_length=1, max_length=600)


class Item(BaseModel):
    name: str = Field(max_length=80)
    qty: int = Field(ge=0, le=99)


class Replace(BaseModel):
    name: str = Field(max_length=80)
    to: str = Field(min_length=1, max_length=80)


class Dish(BaseModel):
    original: str = Field(default="", max_length=80)  # the current name when changing a dish; empty when adding a new one
    name: str = Field(min_length=1, max_length=80)
    price: float = Field(ge=0, le=100000)
    alt: str = Field(default="", max_length=80)
    category: str = Field(default="", max_length=40)


class Link(BaseModel):
    url: str = Field(min_length=8, max_length=800)


class Table(BaseModel):
    table: int = Field(ge=1, le=999)


def _store(request: Request) -> rs.RestaurantStore:
    return request.app.state.restaurant


async def _do(fn, *args):
    try:
        return await asyncio.to_thread(fn, *args)
    except rs.RestaurantError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc


async def _agent(request: Request, coro):
    try:
        return await coro
    except rs.RestaurantError as exc:
        raise HTTPException(status_code=exc.status, detail=exc.message) from exc
    except Exception as exc:  # noqa: BLE001 - the reason stays in the server log, never what was said
        import logging
        logging.getLogger("pr_assistant.restaurant").warning("order step failed: %s", type(exc).__name__)
        raise HTTPException(status_code=502, detail="The order could not be understood just now. Say it again.") from exc


@router.get("/state")
async def state(request: Request, user: User) -> dict:
    agent = request.app.state.restaurant_agent
    await agent.refresh_menu(user["id"])  # a price saved in the owner's online Excel shows up within a minute
    return await asyncio.to_thread(agent.full_state, user["id"])


@router.put("/profile")
async def set_profile(body: Profile, request: Request, user: User) -> dict:
    return await asyncio.to_thread(_store(request).set_profile, user["id"], body.model_dump(exclude_none=True))


@router.get("/menu")
async def menu(request: Request, user: User) -> dict:
    items = await asyncio.to_thread(_store(request).menu, user["id"])
    return {"count": len(items), "items": items}


@router.post("/menu", status_code=201)
async def upload_menu(request: Request, user: User, file: UploadFile = File(...)) -> dict:
    """The owner's menu Excel (Item, Price, optional second name and Category). A new file replaces the old one, and every new bill uses the new prices."""
    data = await file.read(MAX_MENU + 1)
    if len(data) > MAX_MENU:
        raise HTTPException(status_code=413, detail="That menu file is too big.")
    items = await _do(rs.parse_menu_xlsx, data)
    await asyncio.to_thread(_store(request).set_menu, user["id"], items)
    await asyncio.to_thread(_store(request).clear_menu_link, user["id"])  # a file from the phone replaces any online link
    return {"count": len(items), "items": items[:8]}


@router.put("/menu/link")
async def connect_menu_link(body: Link, request: Request, user: User) -> dict:
    """Connect the owner's Excel in OneDrive, SharePoint or Google Sheets (shared as 'Anyone with the link can view'). Prices saved there reach the app within a minute."""
    return await _agent(request, request.app.state.restaurant_agent.connect_link(user["id"], body.url))


@router.delete("/menu/link", status_code=204)
async def disconnect_menu_link(request: Request, user: User) -> Response:
    await asyncio.to_thread(_store(request).clear_menu_link, user["id"])
    return Response(status_code=204)


@router.put("/menu/item")
async def save_dish(body: Dish, request: Request, user: User) -> dict:
    """Change one dish or add a new one, from the Edit menu screen."""
    return await _do(_store(request).save_menu_item, user["id"], body.original, body.name, body.price, body.alt, body.category)


@router.delete("/menu/item", status_code=204)
async def delete_dish(name: str, request: Request, user: User) -> Response:
    await _do(_store(request).delete_menu_item, user["id"], name)
    return Response(status_code=204)


@router.post("/menu/indian", status_code=201)
async def use_indian_menu(request: Request, user: User) -> dict:
    """Loads the ready-made Indian menu (about 300 dishes) as this restaurant's menu: a quick start; the owner then uploads their own prices."""
    items = await _do(rs.parse_menu_xlsx, rs.sample_menu_xlsx())
    await asyncio.to_thread(_store(request).set_menu, user["id"], items)
    await asyncio.to_thread(_store(request).clear_menu_link, user["id"])
    return {"count": len(items), "items": items[:8]}


@router.get("/menu/sample")
async def sample() -> Response:
    return Response(content=rs.sample_menu_xlsx(), media_type=XLSX, headers={"Content-Disposition": 'attachment; filename="DTEK Menu sample.xlsx"'})


@router.post("/listen")
async def listen(request: Request, user: User, audio: UploadFile = File(...)) -> dict:
    """A short piece of speech from the waiter's phone. It is read in memory and dropped; only the resulting order changes are kept."""
    if not _listen.check(user["id"]):
        raise HTTPException(status_code=429, detail="Slow down a little.")
    data = await audio.read(MAX_AUDIO + 1)
    if len(data) > MAX_AUDIO or len(data) < 800:
        raise HTTPException(status_code=422, detail="That audio piece is too long or empty.")
    return await _agent(request, request.app.state.restaurant_agent.listen(user["id"], data))


@router.post("/say")
async def say(body: Say, request: Request, user: User) -> dict:
    """The same as speaking, typed (a backup when the waiter prefers to type, or in a very loud room)."""
    if not _listen.check(user["id"]):
        raise HTTPException(status_code=429, detail="Slow down a little.")
    return await _agent(request, request.app.state.restaurant_agent.say(user["id"], body.text))


@router.put("/orders/{order_id}/item")
async def edit_item(order_id: str, body: Item, request: Request, user: User) -> dict:
    return await _do(_store(request).edit_item, user["id"], order_id, body.name, body.qty)


@router.put("/orders/{order_id}/replace")
async def replace_item(order_id: str, body: Replace, request: Request, user: User) -> dict:
    """Fix a dish that was heard wrongly: the line becomes the dish the waiter picks."""
    return await _do(_store(request).replace_item, user["id"], order_id, body.name, body.to)


@router.put("/orders/{order_id}/table")
async def set_table(order_id: str, body: Table, request: Request, user: User) -> dict:
    return await _do(_store(request).set_table, user["id"], order_id, body.table)


@router.delete("/orders/{order_id}", status_code=204)
async def cancel(order_id: str, request: Request, user: User) -> Response:
    await _do(_store(request).cancel, user["id"], order_id)
    return Response(status_code=204)


async def _bill_out(request: Request, user: dict, bill: dict) -> dict:
    prof = await asyncio.to_thread(_store(request).profile, user["id"])
    return {"bill": bill, "lines": rs.receipt_lines(bill, prof["paper"]), "text": rs.receipt_text(bill, prof["paper"])}


@router.post("/orders/{order_id}/kot")
async def kitchen_slip(order_id: str, request: Request, user: User, again: bool = False) -> dict:
    """The kitchen slip for the dishes not yet sent to the kitchen, ready to print."""
    kot = await _do(_store(request).kot, user["id"], order_id, again)
    prof = await asyncio.to_thread(_store(request).profile, user["id"])
    return {"kot": kot, "lines": rs.kot_lines(kot, prof["paper"])}


@router.post("/orders/{order_id}/bill")
async def make_bill(order_id: str, request: Request, user: User) -> dict:
    """Finishes the table and returns the bill, ready to print (styled lines for the thermal printer) and to read."""
    await request.app.state.restaurant_agent.refresh_menu(user["id"], max_age=15)  # the bill uses the newest prices in the owner's online Excel
    return await _bill_out(request, user, await _do(_store(request).make_bill, user["id"], order_id))


@router.get("/orders/{order_id}/bill")
async def get_bill(order_id: str, request: Request, user: User) -> dict:
    return await _bill_out(request, user, await _do(_store(request).get_bill, user["id"], order_id))


@router.get("/orders/{order_id}/bill.html", response_class=HTMLResponse)
async def bill_page(order_id: str, request: Request, user: User) -> HTMLResponse:
    return HTMLResponse(rs.bill_html(await _do(_store(request).get_bill, user["id"], order_id)), headers={"Cache-Control": "no-store"})
