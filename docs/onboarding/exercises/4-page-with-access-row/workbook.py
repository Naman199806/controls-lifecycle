"""Exercise 4 (SAMPLE data): every page needs a route, an access row and a link from somewhere.
Edit this file, then run `make first-week N=4`."""

ROLES = ("plant_manager", "maintenance", "line_owner", "quality", "controls")
ALL = ROLES

PAGES = {          # route -> title
    "/": "Home",
    "/help": "Help",
    "/lines": "Lines",
}

ACCESS = {         # route -> the roles that may open it (an empty list would be a page nobody can see)
    "/": ALL,
    "/help": ALL,
    "/lines": ALL,
}

LINKS = [          # (from page, to page): a link a person can click
    ("/", "/help"),
    ("/", "/lines"),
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
