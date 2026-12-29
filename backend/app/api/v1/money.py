"""GET /budget and GET /scoring. Everyone on the team can read them. Owner: FS1"""
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends

from app.security import Staff, current_staff
from app.services import supabase
from app.services.views import money

router = APIRouter(tags=["budget and scoring"])
FIELDS = ("version", "audience_fit", "mobility_demand", "measurable_value", "brand_visibility", "min_weeks",
          "cities", "event_types", "low_score_below")


@router.get("/budget")
def budget(_: Staff = Depends(current_staff)) -> dict:
    # months follow Cambodia time, the same as budget_left() in the database
    now = datetime.now(ZoneInfo("Asia/Phnom_Penh"))
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).isoformat()
    settings_row, approved_rows, offer_rows, left = supabase.run_parallel(
        supabase.get_settings,
        lambda: supabase.approved_since(start),
        supabase.open_offers,
        supabase.budget_left,
    )
    return {
        "month": now.strftime("%B %Y"),
        "total": money(settings_row["monthly_budget"]),
        "agreed": money(sum(r["agreed_amount"] for r in approved_rows)),
        "held": money(sum(o["amount"] for o in offer_rows)),
        "left": money(left),
    }


@router.get("/scoring")
def scoring_rules(_: Staff = Depends(current_staff)) -> dict:
    rules = supabase.newest_rules()
    return {k: rules[k] for k in FIELDS}
