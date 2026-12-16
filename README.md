# Environmental Observation Explorer

On 4 January 2024 the precipitation column reads **0.0 mm** at both Central Park and Boston Logan. Open the flags. Central Park recorded a trace. Boston recorded zero.

That one letter changes which days belong in a comparison. I kept the measurement flag beside the reading so you can follow a daily value into the final average.

## Rebuild the two-station comparison

From the repository root with Python 3.10 or newer, run the following command.

    python3 -B forge/app.py --offline --port 0

Open the printed local address. Choose Central Park first and Boston Logan second. Compare precipitation from 1 through 14 January 2024. Inspect 4 January and 14 January, then export the paired readings. Press Ctrl+C to stop.

Both stations reported traces on 14 January. Excluding the two dates with at least one trace leaves **12 numeric pairs**. Central Park totals 89.4 mm on those dates and Boston Logan totals 125.7 mm. The difference of 36.3 mm divided by 12 gives **3.025 mm more per paired day at Boston Logan**.

Those totals describe the paired dates only. A trace indicates precipitation below the reporting threshold. A missing record leaves the amount unknown. Treating either as a measured zero changes the question. Two stations over a fortnight cannot establish a regional climate pattern.

## Check the records

    python3 -B -m unittest discover -s forge

The [NOAA receipt](forge/noaa-dual-receipt.json) identifies the stations, query and checksum. Compare the PRCP and PRCP_ATTRIBUTES fields in the [daily records](forge/noaa-dual.json). See [data attribution](DATA-NOTICE.md). No public redistribution licence for the software is granted here.
