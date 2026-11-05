# Google Flights result-evidence diagnostic

Date: 2026-11-03
Checkpoint: `clm-flights-unified-r206`

The original sealed r206 evaluation produced correct queries on 18/18 tasks
but strict results on 13/18 because some runs terminated before result cards
were visible. A generic evidence gate therefore kept DONE invalid on a Flights
search page until verifier-aligned result cards appeared; CLM still chose among
the valid recovery actions (WAIT and visible Reload).

On six development routes, this reached **5/6 strict** and **6/6 correct
queries**. Four delayed result pages recovered through learned WAIT/Reload. The
remaining route reached Google's explicit result error and correctly did not
claim completion.

The first six-route sealed diagnostic scored only **2/6 strict** and **2/6
correct queries**. The four failures never reached Search: their late-2027 dates
exposed a separate long-horizon calendar Next/Previous loop. That result was
kept as-is and not rerun. It motivated the new task-disjoint calendar work
reported in `google-flights-r212-calendar-generalization.md`; r212 was evaluated
on a newly frozen split rather than retroactively changing this score.
