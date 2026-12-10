/**
 * Mirror of data/rehearsal/stops.json (brief 139: the plant, its machines, its 26 unplanned stops) and
 * data/rehearsal/story.json (brief 150: the cast, the two 30-day windows, the five use cases as dated events).
 * Lakeside Bottling, Line 2 is an invented plant; every person is invented. story.test.ts checks this file
 * agrees with both JSON files field for field. Edit the JSON first, then this file.
 */

export const PLANT_DATA = {
  "plant": "Lakeside Bottling",
  "line": "Line 2",
  "day1": "2027-01-04",
  "pilot_days": 30,
  "report_day": 25,
  "cost_per_hour": 21600,
  "cost_source": "Lakeside Bottling finance, Line 2 contribution margin (invented for the rehearsal)",
  "machines": [
    {
      "name": "Filler",
      "asset": "L2-FILLER"
    },
    {
      "name": "Capper",
      "asset": "L2-CAPPER"
    },
    {
      "name": "Labeler",
      "asset": "L2-LABELER"
    },
    {
      "name": "Case Packer",
      "asset": "L2-CASEPACKER"
    },
    {
      "name": "Palletizer",
      "asset": "L2-PALLETIZER"
    }
  ],
  "stops": [
    {
      "wo": "WO-24101",
      "machine": "Filler",
      "code": "F201",
      "start": "2026-12-06T07:10",
      "minutes": 95,
      "note": "bottle jam at infeed starwheel, cleared + reset"
    },
    {
      "wo": "WO-24108",
      "machine": "Capper",
      "code": "C22",
      "start": "2026-12-08T14:30",
      "minutes": 70,
      "note": "chuck torque fault head 4 - adjusted clutch"
    },
    {
      "wo": "WO-24115",
      "machine": "Filler",
      "code": "F201",
      "start": "2026-12-10T09:05",
      "minutes": 110,
      "note": "jam again infeed, guide rail loose"
    },
    {
      "wo": "WO-24121",
      "machine": "Labeler",
      "code": "L05",
      "start": "2026-12-12T22:40",
      "minutes": 55,
      "note": "label web break, respliced"
    },
    {
      "wo": "WO-24127",
      "machine": "Case Packer",
      "code": "CP31",
      "start": "2026-12-14T03:15",
      "minutes": 80,
      "note": "carton jam at erector"
    },
    {
      "wo": "WO-24130",
      "machine": "Filler",
      "code": "F310",
      "start": "2026-12-15T11:20",
      "minutes": 120,
      "note": "low CO2 pressure, swapped regulator"
    },
    {
      "wo": "WO-24136",
      "machine": "Capper",
      "code": "C22",
      "start": "2026-12-17T16:45",
      "minutes": 85,
      "note": "torque fault, same head"
    },
    {
      "wo": "WO-24142",
      "machine": "Palletizer",
      "code": "P08",
      "start": "2026-12-19T06:00",
      "minutes": 40,
      "note": "light curtain trip, realigned"
    },
    {
      "wo": "WO-24150",
      "machine": "Filler",
      "code": "F201",
      "start": "2026-12-21T13:10",
      "minutes": 100,
      "note": "infeed jam - nobody on nights knew the reset sequence"
    },
    {
      "wo": "WO-24157",
      "machine": "Labeler",
      "code": "L05",
      "start": "2026-12-23T08:30",
      "minutes": 65,
      "note": "web break"
    },
    {
      "wo": "WO-24163",
      "machine": "Case Packer",
      "code": "CP31",
      "start": "2026-12-26T19:55",
      "minutes": 90,
      "note": "carton jam, glue gun clogged"
    },
    {
      "wo": "WO-24170",
      "machine": "Capper",
      "code": "C14",
      "start": "2026-12-28T10:40",
      "minutes": 45,
      "note": "cap chute empty, hopper sensor dirty"
    },
    {
      "wo": "WO-24176",
      "machine": "Filler",
      "code": "F201",
      "start": "2026-12-30T05:25",
      "minutes": 105,
      "note": "jam infeed"
    },
    {
      "wo": "WO-24182",
      "machine": "Capper",
      "code": "C22",
      "start": "2027-01-02T15:15",
      "minutes": 75,
      "note": "torque fault head 4"
    },
    {
      "wo": "WO-24190",
      "machine": "Filler",
      "code": "F201",
      "start": "2027-01-05T08:20",
      "minutes": 60,
      "note": "infeed jam, followed reset steps from manual p.2"
    },
    {
      "wo": "WO-24196",
      "machine": "Capper",
      "code": "C22",
      "start": "2027-01-07T13:00",
      "minutes": 50,
      "note": "torque fault, replaced head 4 clutch (last time it was only adjusted)"
    },
    {
      "wo": "WO-24203",
      "machine": "Labeler",
      "code": "L05",
      "start": "2027-01-09T21:35",
      "minutes": 40,
      "note": "web break, splice"
    },
    {
      "wo": "WO-24209",
      "machine": "Filler",
      "code": "F201",
      "start": "2027-01-12T06:50",
      "minutes": 45,
      "note": "jam - guide rail bolts torqued this time"
    },
    {
      "wo": "WO-24215",
      "machine": "Case Packer",
      "code": "CP31",
      "start": "2027-01-14T10:10",
      "minutes": 55,
      "note": "carton jam, cleaned glue nozzle"
    },
    {
      "wo": "WO-24220",
      "machine": "Palletizer",
      "code": "P08",
      "start": "2027-01-16T17:30",
      "minutes": 30,
      "note": "light curtain"
    },
    {
      "wo": "WO-24226",
      "machine": "Filler",
      "code": "F310",
      "start": "2027-01-19T09:45",
      "minutes": 70,
      "note": "CO2 low, bulk tank changeover"
    },
    {
      "wo": "WO-24233",
      "machine": "Capper",
      "code": "C14",
      "start": "2027-01-21T04:15",
      "minutes": 35,
      "note": "cap chute empty"
    },
    {
      "wo": "WO-24238",
      "machine": "Labeler",
      "code": "L05",
      "start": "2027-01-23T12:00",
      "minutes": 35,
      "note": "web break"
    },
    {
      "wo": "WO-24245",
      "machine": "Case Packer",
      "code": "CP31",
      "start": "2027-01-26T15:40",
      "minutes": 50,
      "note": "carton jam"
    },
    {
      "wo": "WO-24251",
      "machine": "Filler",
      "code": "F201",
      "start": "2027-01-29T07:05",
      "minutes": 40,
      "note": "jam infeed"
    },
    {
      "wo": "WO-24258",
      "machine": "Capper",
      "code": "C22",
      "start": "2027-02-01T11:30",
      "minutes": 45,
      "note": "torque fault head 2"
    }
  ],
  "answers_wrong": {
    "F310": "Pointed at the filler bowl level probe; the real cause was the CO2 supply, not the probe."
  }
} as const;

export const STORY_DATA = {
  "label": "Sample data",
  "industry": "fmcg",
  "baseline": {
    "start": "2026-12-05",
    "end": "2027-01-03"
  },
  "pilot": {
    "start": "2027-01-04",
    "end": "2027-02-02"
  },
  "controller": {
    "machine": "Filler",
    "name": "L2_Filler",
    "file": "plc/L2_Filler.L5X"
  },
  "storeroom": {
    "name": "Lakeside main storeroom",
    "file": "spares/lakeside_storeroom_2027-01-04.csv"
  },
  "cast": [
    {
      "key": "plant_manager",
      "name": "Priya Raman",
      "role": "Plant manager"
    },
    {
      "key": "line_owner",
      "name": "Tom Becker",
      "role": "Maintenance lead, owner of Line 2"
    },
    {
      "key": "night_tech",
      "name": "Luis Ortega",
      "role": "Night-shift maintenance tech"
    },
    {
      "key": "senior_tech",
      "name": "Glen Hartley",
      "role": "Senior filler tech, retired 2026-12-31"
    },
    {
      "key": "new_tech",
      "name": "Aisha Bello",
      "role": "Maintenance tech, joined 2027-01-04"
    },
    {
      "key": "controls_engineer",
      "name": "Ken Mori",
      "role": "Controls engineer"
    }
  ],
  "use_cases": [
    {
      "id": "night-shift-filler-stop",
      "date": "2027-01-12T06:50",
      "machine": "Filler",
      "fault_code": "F201",
      "work_order": "WO-24209",
      "people": [
        "night_tech",
        "line_owner"
      ],
      "fix_saved": {
        "date": "2027-01-05",
        "after": "WO-24190",
        "by": "line_owner"
      },
      "event": "06:50, end of the night shift. The filler stops on F201, bottle jam at the infeed. Tom Becker is off shift; on January 5 he saved the F201 fix to line main. Luis Ortega follows it from the floor app (clear the jam, check the guide rail bolts, reset in Manual then Auto) and the line runs again in 45 minutes. Before the pilot an F201 stop took 102.5 minutes on average."
    },
    {
      "id": "discontinued-ethernet-bridge",
      "date": "2027-01-04",
      "machine": "Filler",
      "device": "ENET_1",
      "catalog_number": "1756-ENBT",
      "bin": "MR-A-04",
      "people": [
        "line_owner"
      ],
      "exposure_hours": 8,
      "event": "Day 1, the day-one report. The filler's EtherNet/IP bridge ENET_1 is a 1756-ENBT, discontinued, and the storeroom shows 0 on hand in bin MR-A-04. It is flagged before it fails, with 1756-EN2T as the replacement for a person to check."
    },
    {
      "id": "unapproved-plc-change",
      "date": "2027-01-18",
      "machine": "Filler",
      "controller": "L2_Filler",
      "people": [
        "controls_engineer",
        "line_owner"
      ],
      "request_filed": "2027-01-19",
      "event": "A rung in L2_Filler's MainRoutine changed with no approved change request. Ken Mori sees it flagged on the line and files the request after the fact on January 19, with the change attached. Racklore only reads the program."
    },
    {
      "id": "retrofit-proves-itself",
      "date": "2027-01-07T13:00",
      "machine": "Capper",
      "fault_code": "C22",
      "work_order": "WO-24196",
      "part": "CP-CLUTCH-H4",
      "people": [
        "line_owner"
      ],
      "before": [
        "WO-24108",
        "WO-24136",
        "WO-24182"
      ],
      "after": [],
      "not_this_head": [
        "WO-24258"
      ],
      "event": "The capper stops on C22, chuck torque fault on head 4, for the fourth time in a month. Each time before, the clutch was adjusted. The manual says adjusting only lasts days, so this time the head 4 clutch is replaced (CP-CLUTCH-H4, $310, on the shelf in CP-01). Head 4 does not fault again in the pilot; the one C22 after it (February 1) is head 2."
    },
    {
      "id": "new-tech-expert-retired",
      "date": "2027-01-29T07:05",
      "machine": "Filler",
      "fault_code": "F201",
      "work_order": "WO-24251",
      "people": [
        "new_tech",
        "senior_tech"
      ],
      "cited": [
        "RF-24 filler manual, page 2 (fault table)",
        "WO-24209 (January 12, the same fault, fixed in 45 minutes)"
      ],
      "event": "Glen Hartley, who knew the filler best, retired on December 31. Aisha Bello, on the line since day 1, gets F201 and asks the line. The answer cites the filler manual's fault table and the January 12 work order; she confirms it and the line runs again in 40 minutes."
    }
  ],
  "rejected_answer": {
    "date": "2027-01-19T09:45",
    "machine": "Filler",
    "fault_code": "F310",
    "work_order": "WO-24226",
    "event": "The answer for F310 pointed at the bowl level probe. The tech rejected it and wrote why: the cause was the CO2 supply. A person confirms before acting."
  }
} as const;
