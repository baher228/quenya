import re

STOCK_PHRASE = re.compile(
    r"^(?:out\s+of\s+stock|sold\s+out|this\s+item\s+is\s+sold\s+out|"
    r"no\s+longer\s+available|currently\s+unavailable)$",
    re.IGNORECASE,
)
SOLD = {"outofstock", "sold", "soldout", "discontinued", "reserved", "unavailable", "closed"}


def stock_key(value):
    status = str(value or "").strip().split("?", 1)[0].rstrip("/").rsplit("/", 1)[-1]
    return re.sub(r"[\s_-]", "", status.rsplit("#", 1)[-1]).casefold()


def is_unavailable(availability: str | None) -> bool:
    return stock_key(availability) in SOLD
