"""PostgreSQL admission and outbound accounting. Callers commit before sending."""

from datetime import timedelta, timezone


class Limit(Exception):
    """Only fixed, user-safe messages may be used."""


class ProviderCooldown(Limit):
    """A provider previously returned HTTP 429."""


async def reserve(conn, cfg, provider, *, thread=None, tokens=0, cooldown=0):
    # Serialize only the short check/increment for this provider across workers.
    await conn.execute(
        "INSERT INTO ta_provider_windows(provider) VALUES (%s) ON CONFLICT DO NOTHING",
        (provider,),
    )
    row = await (
        await conn.execute(
            "SELECT recent, blocked_until FROM ta_provider_windows WHERE provider=%s FOR UPDATE",
            (provider,),
        )
    ).fetchone()
    now = (await (await conn.execute("SELECT clock_timestamp() AS ts")).fetchone())[
        "ts"
    ].astimezone(timezone.utc)
    if cooldown:
        await conn.execute(
            "UPDATE ta_provider_windows SET blocked_until=greatest(blocked_until,%s) WHERE provider=%s",
            (now + timedelta(seconds=cooldown), provider),
        )
        return
    if row["blocked_until"] and row["blocked_until"] > now:
        raise ProviderCooldown("Provider is rate limited. Please try later.")
    day = now.date()
    totals = await (
        await conn.execute(
            """SELECT coalesce(sum(requests),0) AS month,
        coalesce(sum(requests) FILTER (WHERE day=%s),0) AS today
        FROM ta_provider_days WHERE provider=%s AND day BETWEEN %s AND %s""",
            (day, provider, day.replace(day=1), day),
        )
    ).fetchone()
    for period, key, reset in (
        ("MONTH", "month", "next month"),
        ("DAY", "today", "tomorrow"),
    ):
        if totals[key] >= getattr(cfg, provider + "_PER_" + period):
            raise Limit(f"Provider request limit reached. Try again {reset} (UTC).")
    if provider in ("SERPAPI", "OPEN_METEO"):
        recent = [t for t in row["recent"] if t > now - timedelta(minutes=1)]
        if len(recent) >= getattr(cfg, provider + "_PER_MINUTE"):
            raise Limit("Provider request limit reached. Try again in a minute.")
        await conn.execute(
            "UPDATE ta_provider_windows SET recent=%s WHERE provider=%s",
            (recent + [now], provider),
        )
    # Lock daily usage before the workflow, matching reconcile's lock order.
    # A rejected token reservation rolls this increment back in the same transaction.
    await conn.execute(
        """INSERT INTO ta_provider_days(provider,day,requests) VALUES (%s,%s,1)
        ON CONFLICT(provider,day) DO UPDATE SET requests=ta_provider_days.requests+1""",
        (provider, day),
    )
    if thread is not None:
        result = await conn.execute(
            """UPDATE ta_workflow_usage SET charged_tokens=charged_tokens+%s
            WHERE thread_id=%s AND charged_tokens+%s<=%s""",
            (tokens, thread, tokens, cfg.MAX_WORKFLOW_TOKENS),
        )
        if not result.rowcount:
            raise Limit(
                "This trip cannot fit another AI request within its token budget. Try a shorter plan."
            )
    return day


async def reconcile(conn, thread, provider, day, reserved, reported):
    # Missing usage leaves the reservation charged, never invent reported tokens.
    if type(reported) is not int or reported <= 0:
        return
    await conn.execute(
        """UPDATE ta_provider_days SET reported_tokens=reported_tokens+%s
        WHERE provider=%s AND day=%s""",
        (reported, provider, day),
    )
    await conn.execute(
        """UPDATE ta_workflow_usage SET charged_tokens=charged_tokens+%s,
        reported_tokens=reported_tokens+%s WHERE thread_id=%s""",
        (reported - reserved, reported, thread),
    )
