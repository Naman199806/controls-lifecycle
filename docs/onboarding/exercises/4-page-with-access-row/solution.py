ROLES = ("plant_manager", "maintenance", "line_owner", "quality", "controls")
ALL = ROLES

PAGES = {
    "/": "Home",
    "/help": "Help",
    "/lines": "Lines",
    "/first-day": "First day",
}

ACCESS = {
    "/": ALL,
    "/help": ALL,
    "/lines": ALL,
    "/first-day": ALL,
}

LINKS = [
    ("/", "/help"),
    ("/", "/lines"),
    ("/help", "/first-day"),
]


def reachable(start: str = "/") -> set:
    seen, todo = {start}, [start]
    while todo:
        here = todo.pop()
        for a, b in LINKS:
            if a == here and b not in seen:
                seen.add(b)
                todo.append(b)
    return seen
