from datetime import date,timedelta
from common.parse import parse
from common.llm import ask
from common.schemas import TripConstraints
from app.prompts import EXTRACT


def normalize(c,q):
    defaults=parse(q)
    if not c.start_date:
        c.start_date=defaults.start_date
        c.assumptions.extend(defaults.assumptions)
    c.num_days=c.num_days or defaults.num_days
    c.end_date=str(date.fromisoformat(c.start_date)+timedelta(days=c.num_days-1))
    c.style=c.style or "mid"
    return c.model_dump()


async def extract_trip(s):
    q=s["user_query"]
    c=await ask(EXTRACT.format(today=date.today()),q,TripConstraints) or parse(q)
    return {"constraints":normalize(c,q)}
