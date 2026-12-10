# Environmental Observation Explorer

I wanted a station comparison that made incomplete observations and quality information visible rather than treating missing weather records as zero.

## Demonstration

Requires Python 3.10 or later and a local browser. No accounts, services, or
third-party packages are required.

    python3 -B forge/app.py --offline --port 0

Open the printed loopback URL. Open the January archive and review the two official U.S. station examples and their coverage. Use the comparison controls to inspect the observations; this offline demonstration does not request fresh data, infer emergency risk, or guarantee coverage.

Stop the local server with Ctrl+C.

## Measure only the station-days that can support a comparison

**Data flow.** NOAA station record → normalize date, station identity and units while retaining measurement/quality flag → separate trace, numerical zero and missing events → join eligible station-days → export the rows used. For a separate threshold study, fit a reference distribution on earlier readings before testing later ones.

**Decision and evidence.** The January 1–14, 2024 example compares 12 numeric paired observations and gives Boston Logan minus Central Park of 3.025 mm for that comparison. Substituting zero for a trace or unobserved row would change both the measurement and the denominator. A separate Seattle example found 2 of 11 later readings outside the earlier P10–P90 range, versus 1 of 11 outside the earlier min–max. This tests threshold choice on a short chronology; it is not a climate normal.

**Sources, limits and next test.** Sources: official NOAA station archive and the retained receipt. A stronger follow-up would compare alternate station-pair eligibility and a longer independently selected period without using interpolated weather as measured truth.

**Reproduce the screened snapshot.** Run `python3 -B forge/app.py --offline --port 0`; open the printed loopback URL, choose Central Park/Boston Logan and precipitation for January 1–14, 2024. Inspect the trace labels and export paired values; stop with Ctrl+C. The bundle does not need a fresh fetch, paid service, or login.

## Checkout map

- [forge/app.py](forge/app.py)

## Visual evidence

No screenshot is bundled with this review snapshot. The professional case study retains the existing labeled visual evidence.

[Professional case study](https://app.notion.com/p/43298b9d180981fea5bec0a93358a567)

## Sources and redistribution

Private review snapshot; no public distribution license is granted here.

Included references: [DATA-NOTICE.md](DATA-NOTICE.md).
