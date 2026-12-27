# #201 Research: how cardio, conditioning and unrated sets should count toward stress

Prepared 2026-12-04 for issue #201 (it blocks #200, which removes the session labels). This is research only. Nothing in the app has changed.

**Decision (Brian, 2026-12-04), Q3:** unrated lifting sets are **left out** of stress (option A below), not estimated from a recent best. A partly rated session will read lighter than it was, and the app shows how many sets were not scored. As #200 already agreed, this applies from the release day, and earlier days keep their numbers. Q1, Q2 and Q4 and the open questions are still to be decided.

## Bottom line

- **Runs, rides and classes (Q1):** once you rate the session, keep scoring it as **session RPE × minutes** (sRPE × minutes). Of the methods checked, it is the only one that is validated and needs nothing beyond the effort number and the minutes you already enter. Heart-rate methods need a heart-rate source, your max and resting heart rate, and for one method a lab test. The weak point is not the session RPE. It is the conversion factor (29) that turns cardio into "lifting-equivalent" stress, because that number was picked by judgement. A fixed weighting would invent an effort, so it is ruled out. Leaving cardio out entirely would hide real leg fatigue.
- **Heart rate (Q2):** **don't build it now.** Hevy's public API gives no heart-rate data at all. The Fitbit Web API has already been switched off (its own banner says 30 Oct 2026, Google's page says 2 Nov 2026). The replacement, the Google Health API, has the data but comes with heavier sign-in rules. If heart rate is ever added, connect to Google directly, not through Hevy.
- **Unrated lifting sets (Q3):** **keep today's "weight compared with your best recent e1RM", but remove the last fallback.** That fallback, the Wendler formula, quietly treats an unrated set as close to failure. When a lift has no reliable recent best, leave the set out of stress and show that it was left out. Base the "best recent e1RM" only on rated sets, so no guessed number feeds into another.
- **Session RPE's role in lifting (Q4):** **keep it as the small ±15% feel check from #199.** In lifting, session RPE goes up when sets get heavier even if total work goes down, and it can rate lower than your own set-by-set RPEs. It shows how hard a session felt, not how much work was done.
- **What this means for #200:** the "Hypertrophy, half or more sets unrated, so switch to sRPE × minutes" rule needs a label to trigger it, so retire it with the labels. Every lifting session would then be scored set by set. The decisions already made in #200 still hold: runs, rides and classes count only once rated (sRPE × minutes), and circuits with no weighted sets are spread over their movements.
- **Bodyweight sets** still add no stress, because there is no weight to score. Counting them only in set totals is an option for you to decide (see the open questions).

---

## Q1. Sessions with no lifting sets (runs, bike, classes)

**What the app does today.** A verified conditioning or cardio session scores (session RPE × minutes) ÷ 29. Conditioning is spread over knee, hip, push and pull using the session's exercise mappings. Cardio goes 30% to whole-body (central) stress and 70% to muscular (peripheral) stress, with nothing on the patterns (`main.py`, `calculate_stress_scores`, Pathways 2–3). The 29 was chosen so that a moderate session (effort 7, 45 minutes) roughly matches a moderate strength day. That is a judgement call, not a measurement (`main.py`, `_get_conditioning_scaling_factor`).

| Option | What it needs | Evidence | Invents values? |
|---|---|---|---|
| **A. sRPE × minutes (Foster)** | One 0–10 effort rating plus minutes | Strong. Foster's original study found it tracked a heart-rate method consistently in cycling and basketball ([Foster 2001](https://europepmc.org/article/MED/11708692)). In 479 soccer sessions it correlated r = 0.50–0.85 with the Banister, Edwards and Lucia heart-rate methods ([Impellizzeri 2004](https://europepmc.org/article/MED/15179175)). In 735 sessions it averaged r ≈ 0.84 ([Alexiou & Coutts 2008](https://europepmc.org/article/MED/19211944)). A review found 36 validity and reliability studies across sports, ages and levels ([Haddad 2017](https://pmc.ncbi.nlm.nih.gov/articles/PMC5673663/)). | No. It uses your own rating. The ÷29 conversion is an assumption. |
| **B. Heart-rate load (TRIMP)** | Second-by-second heart rate for the session. **Banister:** resting and max heart rate, then heart-rate reserve × minutes × a weighting factor. **Edwards:** minutes in five %-of-max zones, weighted 1–5. **Lucia:** minutes in three zones set by lab-tested breathing thresholds, weighted 1–3 ([Haddad 2017](https://pmc.ncbi.nlm.nih.gov/articles/PMC5673663/); [Lucia 2003](https://europepmc.org/article/MED/12750600)) | Good for steady cardio. Weaker for stop-start work: heart-rate methods agree with sRPE best in "less intermittent", aerobic sessions ([Alexiou & Coutts 2008](https://europepmc.org/article/MED/19211944)). Haddad notes that the Edwards zones were never validated against a known physiological response ([Haddad 2017](https://pmc.ncbi.nlm.nih.gov/articles/PMC5673663/)). | No effort is invented, but max and resting heart rate must be known or estimated. A conversion factor into lifting stress would still be needed. |
| **C. Fixed weighting** (e.g. X stress per minute or per session) | Minutes only | None. No study supports one fixed value across sessions. | **Yes.** It assumes the same effort every time, which breaks your "no invented values" rule. |
| **D. Don't count toward strength fatigue** | Nothing | Not a method. It simply ignores load that the training-load framework treats as real internal stress ([Impellizzeri 2019](https://europepmc.org/article/MED/30614348), abstract only). | No, but it understates fatigue (for example, legs after a hard ride). |

**How each fits a strength-fatigue model.** The app's stress model is built from lifting (percent of max, reps, movement patterns). Any cardio method needs a conversion into that unit. With sRPE × minutes, that conversion is the 29. With TRIMP it would be a new factor that also has to be picked. So heart rate would replace your rating with a sensor reading, but it would not remove the guesswork in the conversion.

**Recommendation: A, sRPE × minutes, counted only once you have rated the session (as already decided in #200).** Keep cardio's whole-body/muscular split. Keep spreading circuits over their movements. Optionally show cardio stress as its own line, so you can see how much of a day's stress came from it.

## Q2. Heart rate as a data source

**Hevy.** Hevy's public API spec ([openapi.json](https://developers.hevy.com/openapi.json), version 0.0.1, downloaded 2026-12-04) has **no heart-rate, calorie or wearable fields**. A workout carries its title, start and end times, description, media and exercises. Each set has type, weight, reps, distance, duration, RPE and a custom metric. Inside the Hevy app, a Bluetooth heart-rate sensor (Fitbit is listed) shows live heart rate, an average and a graph, and these are saved with the workout ([Hevy heart-rate feature page](https://www.hevyapp.com/?p=18526)). That page does not mention any API or export of the data, apart from Strava sync. **The app cannot get heart rate from Hevy today**, and building around Hevy's heart rate would deepen dependence on Hevy.

**Fitbit Web API: already switched off.** Fitbit's developer pages carry a banner: support ended **30 Sep 2026** and the API would be **turned off 30 Oct 2026** ([Fitbit Web API reference](https://dev.fitbit.com/build/reference/web-api/)). Google's own page gives the same end of support but a turn-off date of **2 Nov 2026**, after which requests return "410 Gone" ([About the Google Health API](https://developers.google.com/health/about)). The two official pages disagree on the date. Both are now in the past, but I did not test the live endpoints. For the record, the old API offered:
- your own intraday heart rate through a "Personal" app type, with no approval needed ([Intraday](https://dev.fitbit.com/build/reference/web-api/intraday/));
- exercise logs with average heart rate and minutes per heart-rate zone ([Activity log list](https://dev.fitbit.com/build/reference/web-api/activity/get-activity-log-list/));
- a limit of 150 requests per hour per user, using OAuth 2.0 ([Application design](https://dev.fitbit.com/build/reference/web-api/developer-guide/application-design/)).

**Google Health API (the replacement).**
- **Data available:**
  - heart-rate samples stored at 1-second resolution;
  - time in heart-rate zone and daily heart-rate zones;
  - daily resting heart rate and heart-rate variability;
  - exercise sessions (`exercise`).

  Heart-rate rollups are limited to 14 days per query ([Data types](https://developers.google.com/health/data-types)). An exercise session includes the exercise type, active duration and average heart rate in `metricsSummary` ([Workouts guide](https://developers.google.com/health/data-types/workouts)).
- **Sign-in:**
  - It uses Google sign-in (OAuth 2.0), and old Fitbit tokens cannot be carried over, so the user has to approve access again ([Migration guide](https://developers.google.com/health/migration)).
  - All of its permissions are "Restricted", and a privacy and security review is needed for public use ([About](https://developers.google.com/health/about)).
  - An unverified app is limited to 100 listed test users, and in "Testing" status its sign-in expires every **7 days** ([Setup](https://developers.google.com/health/setup)).
  - Google Cloud also has a "Personal" project type: only the creator's own account can sign in, with no verification, no user cap and no 7-day expiry ([Manage App Audience](https://support.google.com/cloud/answer/15549945?hl=en)). **I could not confirm that Personal projects may use the Google Health API's restricted permissions.** That would need a one-off test with a throwaway project before any build.

**Recommendation: don't add heart rate now.** sRPE × minutes covers Q1 without it. If heart rate is wanted later, connect directly to the Google Health API (not through Hevy), starting with a cross-check: show average heart rate and time in zones next to your session RPE. Only consider TRIMP scoring after a few months of comparing the two side by side.

## Q3. Unrated lifting sets

**What the app does today** (`rpe_table.get_intensity_pct`). It works out how heavy a set was as a share of your max (intensity %), trying three sources in order:
1. **The RPE/RIR table**, if the set has an RPE.
2. **Weight ÷ the lift's best estimated max (e1RM) in the last 12 weeks.**
3. **The Wendler formula**, if the lift has no history.

Whole-body (central) stress = intensity² × reps, and muscular (peripheral) stress = intensity × reps. Sets with no weight score 0.

**An honest flag on step 3.** Under Wendler, intensity works out to 1 ÷ (1 + 0.0333 × reps). The weight cancels out. So every unrated 5-rep set scores about 86% of max, whether it was 95 lb or 315 lb. In the app's RPE table, 5 reps at 85.7% sits between **RPE 9 (85%) and RPE 9.5 (87%)**. The code's own comment says Wendler "assumes working set effort". **This step effectively invents a near-max RPE.** Rep-max formulas like this are built from sets taken to failure ([Reynolds 2006](https://europepmc.org/article/MED/16937972)). The same formula also produces the stored e1RM for a new lift's first unrated sets (`importer.py` → `calculate_e1rm`). That number can then become the "best recent e1RM" in step 2, so the guess carries forward.

**Step 2 is different.** It uses the real weight and reps against a real reference point. It does not assume how close to failure you were. Its limits:
- It doesn't know whether the set was easy or a grinder.
- It reads lower on days when you are weaker than your recent best.
- Percent of max alone ignores rest periods and reps per set ([Scott 2016](https://europepmc.org/article/MED/26780346)).

| Option | Uses | Invents values? | Pros / cons |
|---|---|---|---|
| **A. Leave unrated sets out** | Nothing | No | Simple and honest, but a partly rated session looks lighter than it was, which understates fatigue. |
| **B. Today's full chain (RPE → recent best → Wendler)** | Weight, reps, history | **Yes, at the Wendler step** (assumes near-failure) | Always gives a number, but some of those numbers are guesses. |
| **C. Weight vs recent best, no Wendler; best taken only from rated sets** | Weight, reps, your rated history | No effort assumed. It measures relative load only. | Uses only real numbers. When there is no reference, the set is left out and flagged. Still blind to effort. |
| **D. Volume load (tonnage = weight × reps)** | Weight, reps | No | A standard volume measure, but it gives very different answers from other volume measures when intensity changes ([McBride 2009](https://europepmc.org/article/MED/19130641)). Its unit doesn't combine with the current stress numbers, and bodyweight sets still score 0. |
| **E. Count sets toward volume only (sets per pattern), no stress** | Set count | No | Set counts are a recognised measure of training dose ([Schoenfeld 2017](https://europepmc.org/article/MED/27433992)). This could sit alongside A or C, but it isn't fatigue stress. |

**Recommendation: C, plus showing the number of unrated or left-out sets on the session.** It keeps nearly all of today's behaviour, removes the one hidden guess, and never makes up an RPE. If you'd rather not use a reference max at all, A (with E for volume) is the stricter alternative.

## Q4. Should session RPE be more than the ±15% modifier?

**Evidence for session RPE in lifting:**
- It is reliable: test–retest agreement was 0.88 in [Day 2004](https://europepmc.org/article/MED/15142026), and the review cites 0.95 for McGuigan & Foster ([Haddad 2017](https://pmc.ncbi.nlm.nih.gov/articles/PMC5673663/)).
- It rises with load (%1RM) ([Sweet 2004](https://europepmc.org/article/MED/15574104); [McGuigan 2004](https://europepmc.org/article/MED/24497815)).

**Its limits:**
- **It tracks heaviness, not work.** Sessions of fewer, heavier reps were rated harder even though total work went down ([Sweet 2004](https://europepmc.org/article/MED/15574104); [Day 2004](https://europepmc.org/article/MED/15142026)).
- **It can read lower than your set RPEs.** Session RPE may meaningfully underestimate the average rating given right after each set ([Sweet 2004](https://europepmc.org/article/MED/15574104)).
- **Heart-rate methods don't back it up for lifting.** Haddad's summary table lists only r = 0.25–0.52 between sRPE and heart-rate load for resistance sessions, citing Alexiou & Coutts 2008 ([Haddad 2017](https://pmc.ncbi.nlm.nih.gov/articles/PMC5673663/), Table 2). The Alexiou abstract itself does not break out resistance sessions.
- **Minutes include rest.** A heavy session with long rests gets more "load" from duration alone. This is my own inference, not a finding from the studies above.
- **Many things move the rating.** These include mood, music, heat, caffeine and sleep, and time spent at high intensity affects it more than total duration ([Haddad 2017](https://pmc.ncbi.nlm.nih.gov/articles/PMC5673663/)).

| Option | Effect |
|---|---|
| **A. Keep the ±15% feel check (#199)** | Your set-by-set data stays in charge, and session RPE nudges whole-body stress only. |
| B. Widen the cap (e.g. ±30%) | No evidence that a wider cap is more accurate. One rating would sway the day more. |
| C. Use sRPE × minutes for lifting (today's Hypertrophy fallback) | Replaces measured sets with a heaviness rating × minutes including rest. It would only be needed if sets are unrated, and Q3 covers that case. |

**Recommendation: A, keep #199 as is, and retire option C (the Hypertrophy fallback) with #200.**

## What the app would need to change (for the recommended options)

- `rpe_table.py`:
  - `get_intensity_pct`: drop the Wendler step for stress scoring (return "no intensity" so the set scores 0 and is flagged).
  - `get_best_e1rm`: only use e1RMs from sets that had an RPE or RIR.
  - `calculate_e1rm`/`wendler_e1rm`: check whether e1RM displays elsewhere rely on Wendler before changing them.
- `main.py` (`calculate_stress_scores`):
  - Remove Pathway 4, the Hypertrophy fallback (`HYP_FALLBACK_THRESHOLD`).
  - For Pathways 2–3, choose by what the session contains (no lifting sets; circuits split by movements) and by whether it is rated, not by modality label or "verified" status. This is #200's scope.
  - Return counts of unrated and left-out sets per session.
- `srpe_modifier.py`: no change.
- Session Log UI: show "N sets unrated / not scored". A mockup is needed first.
- Docs: update `docs/hevy-context.md`, release evidence and `docs/release-and-rollback.md` when built.
- No heart-rate work.

## Open questions for Brian

1. **Unrated sets:** is "weight compared with your recent best (from rated sets only)" acceptable, or do you want unrated sets left out of stress entirely?
2. **Rated cardio:** should it add to the same whole-body/muscular stress as lifting (today), or appear as a separate line?
3. **The conversion factor of 29** (a 45-minute session at effort 7 ≈ a moderate lifting day): keep it, or revisit it once you see cardio on its own line?
4. **Bodyweight sets:** keep them at 0, or count them toward sets per pattern only?
5. **Heart rate later:** is a one-off Google sign-in setup worth testing, given the restricted-permission rules?

## Sources

- Hevy public API spec: https://developers.hevy.com/openapi.json (downloaded 2026-12-04; the HTML docs page at https://developers.hevy.com/docs rendered empty to the fetch tool).
- Hevy heart-rate feature page: https://www.hevyapp.com/?p=18526
- Fitbit Web API reference (deprecation banner): https://dev.fitbit.com/build/reference/web-api/
- Fitbit Intraday: https://dev.fitbit.com/build/reference/web-api/intraday/
- Fitbit activity log list: https://dev.fitbit.com/build/reference/web-api/activity/get-activity-log-list/
- Fitbit application design (rate limits, app types): https://dev.fitbit.com/build/reference/web-api/developer-guide/application-design/
- About the Google Health API: https://developers.google.com/health/about
- Google Health API migration guide: https://developers.google.com/health/migration
- Google Health API data types: https://developers.google.com/health/data-types
- Google Health API workouts guide: https://developers.google.com/health/data-types/workouts
- Google Health API setup: https://developers.google.com/health/setup
- Google Cloud, Manage App Audience (Personal user type): https://support.google.com/cloud/answer/15549945?hl=en
- Foster C et al. 2001, J Strength Cond Res 15(1):109–115, PMID 11708692: https://europepmc.org/article/MED/11708692
- Day ML et al. 2004, J Strength Cond Res 18(2):353–358, PMID 15142026: https://europepmc.org/article/MED/15142026
- Sweet TW et al. 2004, J Strength Cond Res, PMID 15574104: https://europepmc.org/article/MED/15574104
- McGuigan MR, Egan AD, Foster C 2004, J Sports Sci Med, PMID 24497815: https://europepmc.org/article/MED/24497815
- Impellizzeri FM et al. 2004, Med Sci Sports Exerc, PMID 15179175: https://europepmc.org/article/MED/15179175
- Impellizzeri FM, Marcora SM, Coutts AJ 2019, Int J Sports Physiol Perform 14(2):270–273, PMID 30614348: https://europepmc.org/article/MED/30614348 (abstract only)
- Haddad M et al. 2017, Front Neurosci, PMC5673663: https://pmc.ncbi.nlm.nih.gov/articles/PMC5673663/
- Alexiou H, Coutts AJ 2008, Int J Sports Physiol Perform, PMID 19211944: https://europepmc.org/article/MED/19211944
- Lucia A et al. 2003, Med Sci Sports Exerc, PMID 12750600 (three-zone TRIMP): https://europepmc.org/article/MED/12750600
- Reynolds JM et al. 2006, J Strength Cond Res, PMID 16937972: https://europepmc.org/article/MED/16937972
- Scott BR et al. 2016, Sports Med, PMID 26780346: https://europepmc.org/article/MED/26780346
- McBride JM et al. 2009, J Strength Cond Res, PMID 19130641: https://europepmc.org/article/MED/19130641
- Schoenfeld BJ et al. 2017, J Sports Sci, PMID 27433992: https://europepmc.org/article/MED/27433992

**Not reached:**
- Banister 1991 (book chapter, "Modeling elite athletic performance") and Edwards 1993 (*The Heart Rate Monitor Book*) are not online. Their methods are described here from Haddad 2017 and Impellizzeri 2004.
- Impellizzeri 2019: the full text is paywalled (the publisher returned 403, and the UTS and Bologna repositories are closed), so only the abstract was used.
- PubMed pages blocked the fetch tool, so abstracts were read from Europe PMC records of the same PubMed IDs.
