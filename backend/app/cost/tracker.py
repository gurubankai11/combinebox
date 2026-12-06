import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

from app.db.database import get_db, utc_now_iso

# Estimated USD per 1,000,000 tokens (input, output). Clearly marked as estimates in UI.
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "claude-sonnet-4-20250514": (3.00, 15.00),
    "claude-opus-4-20250514": (15.00, 75.00),
    "claude-3-5-haiku-latest": (0.80, 4.00),
    "gemini-2.5-pro": (1.25, 10.00),
    "gemini-2.5-flash": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "o3-mini": (1.10, 4.40),
}
DEFAULT_FALLBACK_PRICING = (2.50, 10.00)


def estimate_cost_usd(model: str, input_tokens: int, output_tokens: int, is_mock: bool = False) -> float:
    if is_mock:
        return 0.0
    in_rate, out_rate = MODEL_PRICING_PER_1M.get(model, DEFAULT_FALLBACK_PRICING)
    for prefix, rates in MODEL_PRICING_PER_1M.items():
        if model.startswith(prefix):
            in_rate, out_rate = rates
            break
    cost = (input_tokens / 1_000_000.0) * in_rate + (output_tokens / 1_000_000.0) * out_rate
    return round(cost, 6)


class BudgetExceededError(Exception):
    pass


async def get_daily_limit_usd(db_path: Path | None = None) -> float:
    conn = await get_db(db_path)
    try:
        cur = await conn.execute(
            "SELECT value_json FROM system_settings WHERE key = 'daily_cost_limit_usd'"
        )
        row = await cur.fetchone()
        if row:
            return float(json.loads(row["value_json"]))
        return 10.0
    finally:
        await conn.close()


async def get_today_spend_usd(db_path: Path | None = None) -> float:
    today_prefix = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    conn = await get_db(db_path)
    try:
        cur = await conn.execute(
            """
            SELECT COALESCE(SUM(estimated_cost_usd), 0.0) AS total
            FROM usage_logs
            WHERE is_mock = 0 AND created_at LIKE ?
            """,
            (f"{today_prefix}%",),
        )
        row = await cur.fetchone()
        return round(float(row["total"]) if row else 0.0, 6)
    finally:
        await conn.close()


async def check_daily_budget(is_mock: bool = False, db_path: Path | None = None) -> None:
    if is_mock:
        return
    limit = await get_daily_limit_usd(db_path)
    spent = await get_today_spend_usd(db_path)
    if spent >= limit:
        raise BudgetExceededError(
            f"Estimated daily spend (${spent:.4f}) has reached configured daily limit (${limit:.2f}). "
            "Increase daily_cost_limit_usd in Settings or enable Mock Mode."
        )


async def record_usage(
    provider: str,
    model: str,
    task_id: str | None,
    input_tokens: int,
    output_tokens: int,
    is_mock: bool,
    status: str = "success",
    db_path: Path | None = None,
) -> float:
    cost = estimate_cost_usd(model, input_tokens, output_tokens, is_mock=is_mock)
    conn = await get_db(db_path)
    try:
        await conn.execute(
            """
            INSERT INTO usage_logs (
                id, provider, model, task_id, is_mock,
                input_tokens, output_tokens, estimated_cost_usd, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"use_{uuid.uuid4().hex[:12]}",
                provider,
                model,
                task_id,
                1 if is_mock else 0,
                input_tokens,
                output_tokens,
                cost,
                status,
                utc_now_iso(),
            ),
        )
        if task_id and cost > 0:
            await conn.execute(
                "UPDATE tasks SET estimated_cost_usd = estimated_cost_usd + ? WHERE id = ?",
                (cost, task_id),
            )
        await conn.commit()
    finally:
        await conn.close()
    return cost


async def get_usage_summary(db_path: Path | None = None) -> dict[str, object]:
    today_prefix = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    conn = await get_db(db_path)
    try:
        cur_prov = await conn.execute(
            """
            SELECT provider,
                   COUNT(*) AS requests,
                   SUM(input_tokens) AS input_tokens,
                   SUM(output_tokens) AS output_tokens,
                   SUM(estimated_cost_usd) AS estimated_cost_usd
            FROM usage_logs
            GROUP BY provider
            """
        )
        by_provider = [
            {
                "provider": r["provider"],
                "requests": r["requests"],
                "input_tokens": r["input_tokens"] or 0,
                "output_tokens": r["output_tokens"] or 0,
                "estimated_cost_usd": round(float(r["estimated_cost_usd"] or 0.0), 6),
            }
            for r in await cur_prov.fetchall()
        ]

        cur_tot = await conn.execute(
            """
            SELECT COUNT(*) AS total_requests,
                   COALESCE(SUM(CASE WHEN status != 'success' THEN 1 ELSE 0 END), 0) AS failed_requests,
                   COALESCE(SUM(estimated_cost_usd), 0.0) AS total_estimated_usd
            FROM usage_logs
            """
        )
        tot = await cur_tot.fetchone()

        cur_day = await conn.execute(
            """
            SELECT COALESCE(SUM(estimated_cost_usd), 0.0) AS daily_usd
            FROM usage_logs
            WHERE is_mock = 0 AND created_at LIKE ?
            """,
            (f"{today_prefix}%",),
        )
        day_row = await cur_day.fetchone()
        limit = await get_daily_limit_usd(db_path)

        return {
            "is_estimated_billing_disclaimer": "Costs shown are token-based estimates and may differ from official provider invoices.",
            "daily_estimated_usd": round(float(day_row["daily_usd"] if day_row else 0.0), 6),
            "daily_limit_usd": limit,
            "total_estimated_usd": round(float(tot["total_estimated_usd"] if tot else 0.0), 6),
            "total_requests": int(tot["total_requests"] if tot else 0),
            "failed_requests": int(tot["failed_requests"] if tot else 0),
            "by_provider": by_provider,
        }
    finally:
        await conn.close()
