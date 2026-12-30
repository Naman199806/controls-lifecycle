"""The rehearsal by clicking: what docs/pilot tells each person to do, on the real stack, while the simulated plant runs.

Presses, list choices and file picks are counted; typing is not; a screen opened by its address is counted apart. Every
step leaves a picture. A step that fails is written down and, where the later steps need its result, done through the API
so that one run reports everything."""
from __future__ import annotations

import os
import re
import time
from datetime import datetime, timezone
from typing import Any

from playwright.sync_api import Browser, Page, expect, sync_playwright

import files
import plant as P
from book import settle

PHONE = {"width": 390, "height": 844}
DESK = {"width": 1440, "height": 900}
LONG = 30_000


class Journey:
    def __init__(self, run: Any, browser: Browser) -> None:
        import stack

        self.run, self.book, self.browser = run, run.book, browser
        self.stack = stack
        self.people = {n.key: n for n in stack.NEWCOMERS}
        self.sample = files.make(run.work / "files")
        self.pages: dict[str, Page] = {}
        self.invites: dict[str, str] = {}

    # ---- small things -------------------------------------------------------------------------------
    def page(self, who: str, *, phone: bool = False) -> Page:
        who = "admin" if who in ("IT", "controls") else who        # at a first plant: the same person, one browser
        if who not in self.pages:
            context = self.browser.new_context(base_url=self.run.stack.web, viewport=PHONE if phone else DESK,
                                               is_mobile=phone, has_touch=phone, locale="en-US",
                                               accept_downloads=True)
            context.set_default_timeout(LONG)
            self.pages[who] = context.new_page()
        return self.pages[who]

    def step(self, who: str, name: str, do: Any, *, phone: bool = False, instead: Any = None) -> bool:
        page = self.page(who, phone=phone)
        return self.book.step(who, name, lambda: do(page), page=page, instead=instead)

    def main(self, page: Page) -> Any:
        return page.locator("main").filter(visible=True).first

    def shown(self, locator: Any) -> Any:
        return locator.filter(visible=True).first

    def sign_in(self, page: Page, email: str) -> None:
        page.get_by_label("Work email").fill(email)
        self.book.click(page.get_by_role("button", name="Email me a sign-in link"))
        expect(page.get_by_text(f"Check {email} for a sign-in link")).to_be_visible()
        link = page.request.get(f"{self.run.stack.auth}/_test/magic-link?email={email}").json()["link"]
        self.book.now.clicks += 1                                   # the link in the mail
        page.goto(link)

    # ---- the company and the people ------------------------------------------------------------------
    def company(self) -> None:
        admin = self.people["admin"]

        def sign_up(page: Page) -> None:
            self.book.go(page, "/login")
            self.sign_in(page, admin.email)
            expect(page).to_have_url(re.compile("/onboarding"))
            page.get_by_label("Company name").fill("Sample Bottling Co.")
            self.book.click(page.get_by_role("button", name="Create company"))
            self.book.click(page.get_by_role("button", name="Not now", exact=True))
            page.get_by_label("Plant", exact=True).fill(files.PLANT)
            page.get_by_label("Line", exact=True).fill(files.LINE)
            self.book.click(page.get_by_role("button", name="Continue"))
            self.book.click(page.get_by_role("button", name="Skip for now"))
            settle(page)

        self.step("admin", "Sign up: company, plant and line", sign_up)
        self.sign_the_admin_in()

    def sign_the_admin_in(self) -> None:
        """The API as the admin, for reading what the screens show (and for doing a step that failed)."""
        import psycopg

        import run as R

        admin = self.people["admin"]
        with psycopg.connect(self.run.args.database_url) as conn:
            row = conn.execute("select tenant_id from tenant_member where user_id = %s", [admin.user_id]).fetchone()
        if row is None:                                             # sign-up failed: carry on in the seeded company
            info = self.run.info
            self.run.api = R.Api(self.run.stack, info["user_id"], info["tenant_id"], info["email"])
            return
        self.run.api = R.Api(self.run.stack, str(admin.user_id), str(row[0]), admin.email)
        for p in self.run.api.items("/plants"):
            for line in self.run.api.items(f"/plants/{p['id']}/lines"):
                if line["name"] == files.LINE:
                    self.run.plant_id, self.run.line_id = p["id"], line["id"]

    def invite(self) -> None:
        for who, job in (("operator", "operator"), ("technician", "technician")):
            def send(page: Page, who: str = who, job: str = job) -> None:
                self.book.go(page, "/settings/team")
                main = self.main(page)
                main.get_by_role("textbox", name=re.compile("^Email")).fill(self.people[who].email)
                self.book.choose(main.get_by_role("combobox", name=re.compile(r"^Job(?! for)")), value=job)
                line = main.get_by_role("combobox", name=re.compile(r"^Line(?! for)"))
                self.book.choose(line, value=line.locator("option", has_text=files.LINE).get_attribute("value"))
                self.book.click(main.get_by_role("button", name="Send invite"))
                field = main.locator("input[value*='/invite/']").first
                expect(field).to_be_visible()
                self.invites[who] = field.input_value()
                self.book.now.clicks += 1                           # copy the link

            def join(page: Page, who: str = who) -> None:
                self.book.go(page, self.invites[who])
                self.sign_in(page, self.people[who].email)
                self.book.click(page.get_by_role("button", name="Accept and join"))
                expect(page).not_to_have_url(re.compile("/invite/"))     # each job opens on its own home
                settle(page)

            self.step("admin", f"Invite the {who} with their job and line", send)
            self.step(who, "Sign in from the invite and join", join, phone=True)

    def it_review(self) -> None:
        def pack(page: Page) -> None:
            self.book.go(page, "/trust")
            for name in ("Start here", "Data flow", "Read-only proof"):
                link = page.get_by_role("link", name=re.compile(name)).first
                expect(link).to_be_visible()
                with page.expect_download() as got:
                    self.book.click(link)
                assert os.path.getsize(got.value.path()) > 500, f"{name} is empty"

        def check(page: Page) -> None:
            self.book.go(page, "/it-review")
            expect(page.get_by_role("heading", level=1, name=re.compile("IT review"))).to_be_visible()
            self.book.click(page.get_by_role("button", name="Check again"))
            settle(page)

        self.step("IT", "Download the IT review pack", pack)
        self.step("admin", "Open the live IT self-check", check)

    # ---- the files (brief 329) ------------------------------------------------------------------------
    def bring_files(self) -> None:
        def row(page: Page, name: str) -> Any:
            return self.main(page).get_by_role("list", name="Your files").locator(":scope > li").filter(has_text=name)

        def open_row(page: Page, key: str) -> None:
            self.book.click(row(page, self.sample[key].name).get_by_role("button", name="Continue"))
            expect(page).not_to_have_url(re.compile("add-data/files"))

        def back(page: Page) -> None:
            self.book.now.clicks += 1
            page.go_back()
            expect(page).to_have_url(re.compile("add-data/files"))
            settle(page)

        def choose_all(page: Page) -> None:
            self.book.go(page, "/add-data/files")
            self.book.files(page.locator('input[type=file][aria-label="Your files"]').first,
                            [str(self.sample[k]) for k in ("assets", "storeroom", "stops")])
            expect(self.main(page).get_by_role("list", name="Your files").locator(":scope > li")).to_have_count(3)

        def assets(page: Page) -> None:
            open_row(page, "assets")
            yes = self.main(page).get_by_role("button", name="Yes, the same")
            settle(page)
            while yes.count():
                left = yes.count()
                self.book.click(yes.first)
                expect(yes).to_have_count(left - 1)
                self.book.now.note = "The file's names were asked about"
            self.book.click(self.main(page).get_by_role("button", name=re.compile(r"^Import \d+ machines?")))
            expect(self.main(page).get_by_role("button", name="Import another file")).to_be_visible()
            back(page)

        def storeroom(page: Page) -> None:
            open_row(page, "storeroom")
            expect(self.main(page)).to_contain_text("Saved to")
            back(page)

        def stop_log(page: Page) -> None:
            line = row(page, self.sample["stops"].name)
            kind = line.get_by_role("combobox", name="What it is")
            if line.get_by_role("button", name="Continue").is_disabled():   # "Start, End" are not read as a stop log
                self.book.choose(kind, label="Stop log (MES downtime)")
                self.book.now.note = "The rules could not tell what the file is; chosen by hand. "
            open_row(page, "stops")
            yes = self.main(page).get_by_role("button", name="Yes, the same")
            settle(page)
            asked = 0
            while yes.count():
                left = yes.count()
                self.book.click(yes.first)
                expect(yes).to_have_count(left - 1)
                asked += 1
            self.book.click(self.main(page).get_by_role("button", name="Import file"))
            # "Filer" for "Filler" and "Palletiser" for "Palletizer" match nothing with certainty: their rows wait, and each is
            # asked with the closest names (brief 358). An answer imports the file again.
            for wrote, ours in (("Filer", "Filler"), ("Palletiser", "Palletizer")):
                unsure = self.main(page).get_by_role("combobox", name=f"Which machine is {wrote}")
                expect(unsure).to_be_visible(timeout=60_000)
                expect(self.main(page)).to_contain_text(f"Closest names: {ours}")
                if not asked:
                    self.book.picture(page, "a name nobody knows")
                self.book.choose(unsure, label=f"{ours} ({files.LINE})")
                self.book.click(self.main(page).locator("button:enabled", has_text="It is this one"))
                expect(unsure).to_have_count(0)
                asked += 1
            self.book.now.note += f"{asked} differently spelled names asked about"
            expect(self.main(page)).to_contain_text(re.compile(r"4 of 4 rows · 4 matched"), timeout=60_000)

        self.step("admin", "Choose the files on Add your files", choose_all)
        self.step("admin", "Import the asset register (14 machines)", assets, instead=self.run.make_machines)
        self.book.step("admin", "Check the 14 machines are on the line", self.run.make_machines)
        self.step("admin", "Import the storeroom list", storeroom)
        self.step("admin", "Import last month's stop log, spelled differently", stop_log)

        def manual(page: Page) -> None:
            self.book.go(page, f"/machines/{self.run.machine_ids['M03']}/manuals")
            self.book.files(page.locator('input[type=file]').first, str(self.sample["manual"]))
            review = self.shown(page.get_by_role("button", name="Confirm", exact=True))
            expect(review).to_be_visible(timeout=120_000)
            self.book.picture(page, "scanned manual to review")
            for _ in range(2):                                      # a person confirms what they check
                maker = self.shown(page.get_by_label(re.compile("^Manufacturer")))
                if not maker.count():
                    break
                left = page.get_by_role("button", name="Confirm", exact=True).filter(visible=True).count()
                maker.fill("Sample Machine Works")                  # the manual names none: the person does
                self.book.click(self.shown(page.locator("button:enabled", has_text=re.compile("^Confirm$"))))
                expect(page.get_by_role("button", name="Confirm", exact=True).filter(visible=True)).to_have_count(left - 1)

        self.step("admin", "Upload the scanned manual and confirm what was read", manual)

    # ---- the collector and the connections ------------------------------------------------------------
    def connect(self) -> None:
        run = self.run
        self.step("IT", "Install the collector on the plant PC and check it", lambda page: run.install_collector())
        kinds = {"opcua": "OPC UA", "mqtt": "MQTT / Sparkplug B"}

        def create(page: Page, conn: str) -> None:
            kind, label = P.CONNECTIONS[conn]
            self.book.go(page, "/settings/integrations/connections")
            self.book.click(self.shown(page.get_by_role("button", name="Connect a line")))
            dialog = page.get_by_role("dialog", name="Connect a line")
            select = dialog.get_by_label("Line", exact=True)
            expect(select.locator("option", has_text=files.LINE)).to_have_count(1)
            if select.locator("option:checked").inner_text() != f"{files.PLANT} · {files.LINE}":   # one line: preselected
                self.book.choose(select, label=f"{files.PLANT} · {files.LINE}")
            radio = dialog.get_by_role("radio", name=kinds[kind])
            if not radio.is_checked():                                  # a person presses only what is not set
                self.book.click(radio)
            dialog.get_by_label("Endpoint name").fill(label)
            self.book.click(dialog.get_by_role("button", name="Continue"))
            expect(page).to_have_url(re.compile(r"connections\?id="))
            run.connections[conn] = page.url.split("id=")[1].split("&")[0]
            self.book.click(self.shown(page.get_by_role("button", name="Copy command")))   # the wizard opens on it

        for conn in P.CONNECTIONS:
            self.step("controls", f"Connect a line: {P.CONNECTIONS[conn][1]}", lambda page, c=conn: create(page, c))
        run.create_connections_by_api()                             # whatever could not be made by clicking
        self.step("controls", "Type each source's address on the plant PC", lambda page: run.type_the_addresses())
        self.step("controls", "Wait for the collector to list what each source holds", lambda page: run.wait_browsed())

        def approve(page: Page) -> None:
            """Brief 365: one screen for the line. Names the tags spell differently first, then one approval a group."""
            self.book.go(page, f"/settings/integrations/connections?id={run.connections['A']}")
            screen = page.get_by_test_id("signal-approval")
            expect(screen.get_by_test_id("signal-group").first).to_be_visible()
            unread = screen.get_by_text("No value read yet")            # the collector reads them within a minute
            end = time.monotonic() + 240
            while unread.count() and time.monotonic() < end:
                page.wait_for_timeout(10_000)
            expect(unread).to_have_count(0)
            spelled = {m.tag: m.name for m in P.MACHINES}
            questions = screen.get_by_role("group", name=re.compile("^Which machine is "))
            asked = 0
            while questions.count():
                left = questions.count()
                card = questions.first
                wrote = re.search("“(.*)”", card.get_attribute("aria-label")).group(1)
                yes = card.get_by_role("button", name=f"Yes, it is {spelled[wrote]}", exact=True)
                if yes.count():
                    self.book.click(yes)
                else:
                    self.book.choose(card.get_by_role("combobox"), label=spelled[wrote])
                    self.book.click(card.get_by_role("button", name="It is this one"))
                expect(questions).to_have_count(left - 1)
                asked += 1
            expect(screen.get_by_role("button", name="Approve this signal")).to_have_count(0)
            self.book.picture(page, "signals in groups")
            for box in screen.get_by_label("Ideal cycle time, seconds").all():
                box.fill(str(P.MACHINES[0].ideal_cycle_s))              # every machine of the sample line has the same
            groups = screen.get_by_test_id("signal-group")
            approved = 0
            while groups.count():
                left = groups.count()
                self.book.click(groups.first.get_by_role("button", name=re.compile("^Approve: ")))
                expect(groups).to_have_count(left - 1, timeout=60_000)
                approved += 1
            self.book.click(screen.get_by_role("button", name=re.compile(r"^Turn on \d+ connections?$")))
            expect(screen.get_by_role("button", name=re.compile("^Turn on "))).to_have_count(0, timeout=60_000)
            total = 0
            for conn in P.CONNECTIONS:                                  # every signal, on the right machine, as approved
                saved = run.api.call("GET", f"/connections/{run.connections[conn]}/map")["items"]
                got = {(i["address"], i["machine_id"], i["role"]) for i in saved}
                want = {(i["address"], i["machine_id"], i["role"]) for i in run.map_items(conn)}
                assert got == want, f"{conn}: missing {sorted(want - got)[:3]}, extra {sorted(got - want)[:3]}"
                total += len(got)
            self.book.now.note = f"{total} signals: {asked} names asked about, {approved} group approvals"

        def by_api() -> None:
            for conn in P.CONNECTIONS:
                cid = run.connections[conn]
                run.api.call("PUT", f"/connections/{cid}/map", json={"items": run.map_items(conn)})
                run.api.call("POST", f"/connections/{cid}/status", json={"on": True})

        self.step("controls", "Approve the signals in groups and turn on", approve, instead=by_api)

        def few_enough() -> None:
            mine = [s for s in self.book.steps if s.name.startswith(("Connect a line:", "Approve the signals"))]
            clicks = sum(s.clicks for s in mine)
            assert clicks < 30, f"connecting {len(P.MACHINES)} machines took {clicks} clicks"
            self.book.now.note = f"{clicks} clicks to connect {len(P.MACHINES)} machines"

        self.book.step("controls", "Count the clicks it took to connect the plant", few_enough)
        self.step("controls", "Wait for the first values", lambda page: run.wait_for_values())

    # ---- the line map: drafted layout, areas, 3D (briefs 343, 351, 352, 353) --------------------------
    def draw(self) -> None:
        line = self.run.line_id

        def draft(page: Page) -> None:
            self.book.go(page, f"/lines/{line}/map")
            self.book.click(self.shown(page.get_by_role("link", name="draft a map from the machine list")))
            order = page.get_by_role("list", name="Machines in the order product flows")
            expect(order.locator("li")).to_have_count(len(P.MACHINES))
            self.book.click(page.get_by_role("button", name="Use this draft"))
            expect(self.shown(page.get_by_test_id("save-status"))).to_contain_text("Draft saved")

        def real_size(page: Page) -> None:
            self.book.click(self.shown(page.locator('[data-testid="layout-canvas"] [data-item][data-kind="machine"]')))
            self.book.picture(page, "a machine picked")
            self.book.click(self.shown(page.get_by_role("button", name="Size", exact=True)))
            for label, metres in (("Width", "2.4"), ("Depth", "1.6")):
                box = self.shown(page.get_by_label(label, exact=False))
                box.fill(metres)
                box.press("Tab")

        def see_and_publish(page: Page) -> None:
            self.book.click(self.shown(page.get_by_role("button", name="See in 3D")))
            expect(self.shown(page.locator("[data-draft-3d]"))).to_be_visible()
            page.wait_for_timeout(3000)
            self.book.picture(page, "see in 3D")
            self.book.click(self.shown(page.get_by_role("button", name="Close the 3D view")))
            self.book.click(self.shown(page.get_by_role("button", name="Publish")))
            expect(page.get_by_role("button", name="Publish now")).to_be_visible()
            self.book.picture(page, "before you publish")
            self.book.click(page.get_by_role("button", name="Publish now"))
            expect(self.shown(page.get_by_test_id("save-status"))).to_contain_text("Published")

        def areas(page: Page) -> None:
            self.book.go(page, f"/lines/{line}/map")
            self.book.click(self.shown(page.get_by_role("button", name="Edit areas")))
            self.book.click(self.shown(page.get_by_role("button", name="Approve areas")))
            expect(self.shown(page.locator("[data-areas-status]"))).to_contain_text("Areas approved")
            self.book.picture(page, "the line map with areas")
            self.book.click(self.shown(page.get_by_role("link", name="3D view", exact=True)))
            expect(self.shown(page.locator("[data-line-3d]"))).to_be_visible()
            page.wait_for_timeout(5000)

        self.step("admin", "Draft the layout from the machine list", draft)
        self.step("admin", "Give one machine its real size", real_size)
        self.step("admin", "See it in 3D, then publish", see_and_publish)
        self.step("admin", "Approve the areas and open the 3D view", areas)

    # ---- during the shift ------------------------------------------------------------------------------
    def fix_from_the_map(self) -> None:
        line, plant = self.run.line_id, self.run.plant
        filler = self.run.machine_ids["M03"]

        def on_it(page: Page) -> None:
            plant.wait_for(90)
            self.book.go(page, f"/lines/{line}/map")
            row = self.shown(page.locator(f'button[data-row="{filler}"]'))   # a phone lists the line, no drawing
            expect(row).to_be_visible(timeout=60_000)
            self.book.click(row)
            fix = page.locator(f'[data-fix-card="{filler}"]')
            expect(fix, "the stopped Filler offers the fix on the map").to_be_visible(timeout=60_000)
            self.book.click(fix.get_by_role("button", name="I'm on it"))
            expect(fix).to_contain_text(re.compile("on it", re.I))

        def close_it(page: Page) -> None:
            plant.wait_for(265)                                     # the machine is running again
            fix = page.locator(f'[data-fix-card="{filler}"]')
            self.book.click(fix.get_by_role("button", name="Close it with the cause"))
            fix.get_by_label("Cause", exact=True).fill("Sample: bottle jam at the infeed star wheel")
            fix.get_by_label("What you did").fill("Sample: cleared the jam and reset the guide rail")
            name = fix.get_by_label("Your name")
            if name.count() and not name.input_value():
                name.fill(self.people["operator"].name)
            self.book.click(fix.get_by_role("button", name="Save the fix"))
            expect(fix.get_by_role("button", name="Save the fix")).to_have_count(0)

        self.step("operator", "Take the stopped machine from the map", on_it, phone=True)
        self.step("operator", "Close it with the cause", close_it, phone=True)

    def ask(self) -> None:
        def might_be(page: Page) -> None:
            self.book.go(page, f"/machines/{self.run.machine_ids['M03']}/troubleshoot?fault=F12")
            text = self.main(page).inner_text()
            self.book.now.note = ("'might be this page' is offered" if "might be" in text.lower()
                                  else "no 'might be this page' for F12 (the sample manual's table has other codes)")

        def assistant(page: Page) -> None:
            self.book.go(page, f"/lines/{self.run.line_id}/ask")
            box = self.shown(page.get_by_role("textbox", name=re.compile("Ask about")))
            box.fill("Why did the Filler stop today and what fixed it?")
            self.book.click(self.shown(page.get_by_role("button", name="Ask", exact=True)))
            expect(self.shown(page.get_by_role("list", name="Sources"))).to_be_visible(timeout=60_000)

        self.step("technician", "Look up the fault code on the machine", might_be, phone=True)
        self.step("technician", "Ask the line what happened", assistant, phone=True)

    # ---- after the shift -------------------------------------------------------------------------------
    def handover(self) -> None:
        line = self.run.line_id
        sent: dict[str, str] = {}
        gone = next(m.name for m in P.MACHINES if m.conn == P.GONE[0])

        def draft_and_send(page: Page) -> None:
            self.book.go(page, f"/lines/{line}/shift")
            self.book.click(self.shown(page.get_by_role("button", name="Handover for the running shift")))
            expect(self.main(page)).to_contain_text("Draft from this shift's data")
            expect(self.shown(page.get_by_test_id("not-read-what"))).to_contain_text(gone)     # brief 358
            self.book.picture(page, "handover draft")
            page.get_by_label("Your name (outgoing)").fill(self.people["operator"].name)
            page.get_by_label("Safety events (outgoing)").fill("0")
            self.book.click(self.shown(page.get_by_role("button", name="Send handover")))
            expect(self.main(page)).to_contain_text("handed over by")
            sent["url"] = page.url

        def acknowledge(page: Page) -> None:
            self.book.go(page, sent.get("url") or f"/lines/{line}/shift")
            card = self.main(page)
            card.get_by_label("Your name", exact=True).fill(self.people["technician"].name)
            self.book.click(self.shown(page.get_by_role("button", name="Acknowledge handover")))
            expect(card).to_contain_text("Acknowledged by")

        def live_numbers(page: Page) -> None:
            self.book.go(page, f"/lines/{line}/handover")
            self.book.click(self.shown(page.get_by_role("button", name=re.compile("Draft handover"))))
            settle(page)

        self.step("operator", "Draft and send the shift handover", draft_and_send, phone=True)
        self.step("technician", "Read and acknowledge the handover", acknowledge, phone=True)
        self.step("admin", "Open the handover from live data", live_numbers)

    def weekly_review(self) -> None:
        def meet(page: Page) -> None:
            today = datetime.now(timezone.utc).date().isoformat()                       # the shift is in this week
            self.book.go(page, f"/lines/{self.run.line_id}/review?week={today}")
            expect(self.shown(page.get_by_test_id("not-read-what"))).to_be_visible()                  # brief 358
            self.book.go(page, f"/lines/{self.run.line_id}/review")
            expect(page.get_by_test_id("week-title")).to_be_visible()
            self.book.picture(page, "the week")
            self.book.click(self.shown(page.get_by_role("button", name="Start meeting mode")))
            meeting = page.get_by_test_id("meeting")
            expect(meeting).to_be_visible()
            here = meeting.get_by_role("checkbox").first
            if here.count():
                self.book.click(here)
            for _ in range(8):
                onward = meeting.get_by_role("button", name="Next screen")
                if not onward.count() or not onward.is_enabled():
                    break
                self.book.click(onward)
            self.book.click(meeting.get_by_role("button", name="Close the meeting"))

        self.step("admin", "Hold the weekly review", meet)

    def numbers_on_screen(self) -> list[dict[str, Any]]:
        """The line's KPI page and the map, opened fresh: what they print is what the API holds, and the constraint is
        the one the plant's log gives."""
        import truth as T

        checks: list[dict[str, Any]] = []
        line = self.run.line_id

        def kpi_page(page: Page) -> None:
            self.book.go(page, f"/lines/{line}/kpis")
            current = self.run.api.call("GET", f"/lines/{line}/kpis", params={"days": 7})["current"]
            self.book.click(self.shown(self.main(page).locator("summary", has_text="OEE per day")))   # Quality is here
            text = self.main(page).inner_text()
            for key in ("availability", "performance", "quality", "oee"):
                value = current[key]
                wanted = {f"{value * 100:.1f}%", f"{value * 100:.0f}%", f"{value * 100:.1f} %"} if value else set()
                found = next((w for w in wanted if w in text), None)
                checks.append({"what": f"KPI page shows the line's {key}", "ok": found is not None,
                               "the plant": sorted(wanted), "the product": found or "not on the page"})

        def constraint(page: Page) -> None:
            self.book.go(page, f"/lines/{line}/map")
            want = T.constraint(self.run.plant.readings(), datetime.now(timezone.utc))
            want_name = next((m.name for m in P.MACHINES if m.key == want), None)
            # One PLC's clock is seven minutes behind, more than the gap its machine's start is shown after the one
            # holding the line back: the map says the order is not certain and marks neither (brief 366, item 4).
            late = next(m.name for m in P.MACHINES if m.conn == P.BEHIND[0])
            note = page.get_by_test_id("order-note").filter(visible=True)
            expect(note).to_be_visible(timeout=60_000)
            said = note.inner_text()
            marked = page.locator("[data-machine][data-constraint]").filter(visible=True).count()
            checks.append({"what": "no machine is named while a wrong clock leaves the order open",
                           "ok": want_name in said and late in said and not marked,
                           "the plant": [want_name, late], "the product": said})

        def line_page(page: Page) -> None:
            self.book.go(page, f"/lines/{line}")
            gone = next(m.name for m in P.MACHINES if m.conn == P.GONE[0])
            expect(self.shown(page.get_by_test_id("not-read-what"))).to_contain_text(gone, timeout=60_000)
            self.book.picture(page, "the line says what was not read")

        self.step("admin", "See the line's page", line_page)
        self.step("admin", "Read the line's numbers", kpi_page)
        self.step("admin", "See what holds the line back", constraint)
        return checks

    def update_and_leave(self) -> None:
        def update(page: Page) -> None:
            self.book.go(page, "/admin/collectors")
            expect(page.get_by_role("heading", level=1, name="Collectors")).to_be_visible()
            self.book.click(self.shown(page.get_by_role("button", name=re.compile("^Manage "))))
            self.book.click(self.shown(page.get_by_role("button", name="Pause updates")))
            self.book.click(self.shown(page.get_by_role("button", name="Resume updates")))

        def hand_over(page: Page) -> None:
            self.book.go(page, "/workspace/handover")
            who = self.shown(page.get_by_label("Who is leaving"))
            value = who.locator("option", has_text=self.people["technician"].name).get_attribute("value")
            self.book.choose(who, value=value)
            to = self.shown(page.get_by_label("Move it to"))
            if to.count():
                self.book.choose(to, index=1)
                self.book.click(self.shown(page.get_by_role("button", name="Hand over everything")))
                settle(page)

        def remove(page: Page) -> None:
            self.book.go(page, "/settings/team")
            row = page.locator(f'[data-team-row="{self.people["technician"].email}"]')
            self.book.click(row.get_by_role("button", name="Remove", exact=True))
            self.book.click(page.get_by_role("button", name="Remove member"))
            expect(row).to_have_count(0)
            gone = self.pages["technician"]
            api = self.run.stack.api
            told: list[tuple[int, str]] = []
            gone.on("response", lambda r: told.append((r.status, r.url))
                    if r.url.startswith(api) and r.request.method != "OPTIONS" else None)
            # brief 384: the frame asks for nothing without a company; what the page itself had begun to ask is refused
            with gone.expect_response(lambda r: r.url.startswith(api) and r.status == 401):
                gone.goto("/")
            expect(gone).to_have_url(re.compile(r"/onboarding"))
            settle(gone)
            open_to_all = ("/tenants/me", "/health", "/telemetry/web")
            got = [u for status, u in told if status < 400 and not u.split("?")[0].endswith(open_to_all)]
            assert not got, f"the removed person still got an answer from {got}"

        self.step("admin", "See the collector and hold its updates", update)
        self.step("admin", "Hand over the leaver's work", hand_over)
        self.step("admin", "Remove the person who left", remove)


def run(rehearsal: Any) -> dict[str, Any]:
    with sync_playwright() as play:
        browser = play.chromium.launch()
        try:
            j = Journey(rehearsal, browser)
            j.company()
            j.invite()
            j.it_review()
            if not rehearsal.line_id:                                # sign-up did not make them
                rehearsal.make_machines()
            j.bring_files()
            j.connect()
            j.draw()
            rehearsal.begin_shift()
            j.fix_from_the_map()
            j.ask()
            rehearsal.book.step("plant", "A shift with scripted stops and three dropped links", rehearsal.after_shift)
            numbers: dict[str, Any] = {"checks": []}
            rehearsal.book.step("admin", "Compare every number with the plant",
                                lambda: numbers.update(rehearsal.numbers()))
            j.handover()
            j.weekly_review()
            numbers["checks"] += j.numbers_on_screen()
            j.update_and_leave()
            return numbers
        finally:
            browser.close()


__all__ = ["run", "Journey"]
