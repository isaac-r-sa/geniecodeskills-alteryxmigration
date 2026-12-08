# infa_03 · IDMC (Informatica Cloud CDI) customer-loyalty program · LEARNINGS

Test id `infa_03_idmc_loyalty` · schema `daphnedemos_catalog.mig_cx_infa_03` · tool: Informatica skill
`OtherPlatforms/informaticaToLakeflowDesigner` (SKILL.md 2026-11-21, designer_gen.py v2, templates unchanged; verified
identical to the repo copies). Source: IDMC asset export, **reconstructed** (see "Caveat on the source"). Synthetic data only.

**Headline:** the skill's claim that Informatica Cloud (CDI) exports "read the same way" as PowerCenter is not usable as
written. Step 1 is a PowerCenter XML element table, and the IDMC export has no `SOURCE`, `TRANSFORMFIELD` or `CONNECTOR`
elements. The graph lives in JSON links, the parameters are `IN_OUT` with persistence, and the orchestration is in
separate `.MTT` and `.TASKFLOW.xml` assets. Once the graph is read by hand, the business logic converts well: the
baseline gets 9 of 11 targets right, and the two misses are a skill rule (rank ties) and my own spec bug. The real gaps are
the orchestration semantics: the watermark write-back, the Decision, error paths, the taskflow input parameter, and the
subtaskflow. The baseline job silently does none of those.

---

## Caveat on the source (read first)

No real CDI export exists in the repo or in this environment, and I did not have one. `tools/gen_source.py` writes a
**reconstruction from the brief**: `exportMetadata.v2.json`, `Explore/LOYALTY_PROJ/Loyalty/mappings/*.DTEMPLATE/mapping.json`
(unzipped, `@3.0 mapping`-style JSON with `transformations`, `ports` with `portType`, `links`, `parameters`, `dynamicFieldRules`),
`mappingTasks/*.MTT` (JSON with `inOutParameters`, `runtimeEnvironment`, `sessionOptions`), `taskflows/*.TASKFLOW.xml`,
`mapplets/`, `connections/`. The key names are mine. **Before this conversion is trusted, someone must diff this layout
against a real CDI export** (learning L-02 asks for exactly that). The transformation semantics are the ones the brief
specified: Hierarchy Parser, Structure Parser, Hierarchy Builder, Data Masking, Mapplet, Lookup (Return any / Return all /
Report error), Router, Joiner (Detail Outer), Aggregator, Rank, Sequence, Union by name, Normalizer, Filter with advanced
condition, Web Services Consumer, dynamic field rules, `$$LastRunTime` in-out with SETMAXVARIABLE.

---

## 1. Test case summary

### 1.1 Source objects (IDMC project `LOYALTY_PROJ`, folder `Loyalty`)

```
exportMetadata.v2.json
Explore/LOYALTY_PROJ/Loyalty/
  mapplets/mplt_STD_MEMBER                          shared; used by m_LO_MEMBER_MASKED and m_LO_MEMBER_SCD2
  mappings/
    m_LO_EVENTS_FLATTEN     Hierarchy Parser (member > transactions > line_items / redemptions), Structure Parser (device JSON),
                            Normalizer (coupon_1..3), Filter advanced, Joiner, $$LastRunTime SETMAXVARIABLE, 3 targets (append)
    m_LO_MEMBER_MASKED      mplt_STD_MEMBER, Sorter + row-order variable port (keep latest), Data Masking, dynamic rule prefix_* -> mem_*
    m_LO_POINTS_EARN        Joiner, Lookup (tier, equality), Lookup (campaign, date range, Return any), Router EARN/REVERSAL,
                            Expression, REDEEM rows, Union by name, Sorter, Sequence
    m_LO_TIER_REQUAL        Expression, Filter ($$AS_OF 12-month window), Aggregator, Joiner Detail Outer, Lookup range (Report error),
                            Rank Top 2 (ties), 2 targets
    m_LO_POINTS_EXPIRY      Aggregator, Joiner, Sorter, Expression with variable ports (FIFO), Aggregator; fraud self-join (24h range) + Aggregator; 2 targets
    m_LO_MEMBER_SCD2        mplt_STD_MEMBER, Sorter, Lookup (current dim), MD5 change detection, Router, Sequence, Update Strategy DD_INSERT / DD_UPDATE
    m_LO_MEMBER_SUMMARY     Joiner Detail Outer, Lookup Return all (partner offers), Aggregator, Web Services Consumer (REST, MANUAL), Expression, Hierarchy Builder (JSON)
  mappingTasks/           mt_load_events (in-out $$LastRunTime, On Error Ignore), mt_member_masked, mt_member_scd2, mt_points_earn,
                          mt_tier_requal, mt_points_expiry (Custom error handling), mt_member_summary
  taskflows/
    tf_LO_LOYALTY_DAILY.TASKFLOW.xml   input p_as_of; file listener (arrival) on incoming/events; parallel start;
                                       Decision $mt_load_events.output.Success_Target_Rows > 0; Jump; Subtaskflow; Wait; Command; Notification
    stf_TIER_AND_SUMMARY.TASKFLOW.xml  mt_tier_requal -> mt_member_summary
  connections/, runtimeEnvironments.json
```

Dependencies: m_LO_EVENTS_FLATTEN is the root. m_LO_POINTS_EARN depends on the staging table and on m_LO_MEMBER_MASKED.
m_LO_POINTS_EXPIRY depends on the ledger. m_LO_TIER_REQUAL depends on staging and masked members. m_LO_MEMBER_SUMMARY depends on
tier and expiry. m_LO_MEMBER_SCD2 is independent. The watermark (`lo_watermark`) is written by the mapping task after the
load, and the Decision reads that task's output count.

### 1.2 Data (synthetic, `tools/gen_data.py`, seed 20261207)

- `members.csv`: 640 rows (600 members plus 40 older duplicate versions), with mixed-case and padded keys, NULL vs `''`
  emails, phone and card variants (spaces in PANs), stale tier codes (`gold `, `Silver`, `XX`), and NULL country.
- `loyalty_events.json`: 534 member objects, 1,657 transactions, about 3,900 line items, about 230 redemptions, coupon_1..3.
  Traps: Feb-30 timestamps, status `posted ` / `VOID` / NULL, qty 0 and NULL, unit price with NULL discount, malformed device
  JSON, a fraud burst (5 redemptions in 2 hours for 3 members), exact redemption-time ties, an orphan member `M09999`.
- 12 **late-arriving** transactions with timestamps before the watermark that never reached staging (lost by design of the
  watermark; both the reference and the Designer output drop them, which matches the source semantics).
- Controlled cases: a rank tie at the Top-2 cutoff (10,500.00 rank 1, two members at 9,999.00 both rank 2), and two SILVER
  members buying 1 x 1.20 (1.20 x 1.25 = 1.50 exactly, ROUND HALF_UP = 2 points).
- Campaign key with a trailing space (`BEAUTY `) and an open-ended window (end date NULL). Campaign windows do not overlap
  per category (asserted), so "Return any" is deterministic in this data.
- Pre-run staging state (`hist/`): staging already holds everything with txn_ts <= watermark that was loaded earlier.

### 1.3 Targets and row counts (expected, `tools/expected.py`, independent reference)

| Target | Mapping | Rows | Notes |
|---|---|---|---|
| lo_stg_txn_line | m_LO_EVENTS_FLATTEN (append) | 3,249 | hist + increment |
| lo_stg_redemption | m_LO_EVENTS_FLATTEN (append) | 229 | |
| lo_stg_coupon | m_LO_EVENTS_FLATTEN (append) | 566 | blank coupons dropped |
| lo_member_masked | m_LO_MEMBER_MASKED | 600 | latest row per member, masked, `mem_*` |
| lo_points_ledger | m_LO_POINTS_EARN | 3,477 | EARN / REVERSAL / REDEEM, sequence ledger_id |
| lo_member_tier | m_LO_TIER_REQUAL | 600 | 12-month signed spend, requal flag |
| lo_tier_top_spenders | m_LO_TIER_REQUAL | 9 | Rank Top 2 per tier, ties |
| lo_points_expiry | m_LO_POINTS_EXPIRY | 511 | FIFO lots, 12-month expiry |
| lo_fraud_flag | m_LO_POINTS_EXPIRY | 229 | > 3 redemptions in any 24h window (8 flagged) |
| dim_member | m_LO_MEMBER_SCD2 | 742 | SCD2, 600 current |
| lo_member_summary | m_LO_MEMBER_SUMMARY | 600 | JSON per member (Hierarchy Builder) |

Business rules, all from the source semantics (not from the Designer output):
- Watermark: `txn_ts > $$LastRunTime` (lo_watermark seed 2026-10-31 00:00:00). Late arrivals are dropped.
- Earn = `ROUND_HALF_UP(net * tier_mult * campaign_mult, 0)`, GIFTCARD earns 0, REVERSAL is negative, REDEEM is `-points_used`.
  Orphan members do not earn (inner join to the master).
- 12-month spend = signed net in `(AS_OF - 12m, AS_OF]`, AS_OF = 2026-12-07. Tier by range, requal when the tier differs from the stale source tier.
- FIFO expiry: lots ordered by (earn_date, ledger_id); debits consume oldest first; expires_on = earn + 12 months; expired if expires_on <= AS_OF.
- Fraud: redemptions of the same member with redeem_ts in `[t - 24h, t]`, inclusive of simultaneous rows; flagged if the count is > 3.

### 1.4 Pipeline shape converted

One Lakeflow Job per IDMC taskflow. Mapping tasks become notebook tasks on the Designer files. The subtaskflow was **flattened** (see L-11).

---

## 2. Results

Validation: `validate.py` (shared) and `validate_strict.py` (my copy; second-grain timestamps, see L-16). Both are
set-based in both directions, numeric tolerance 0.01.

| Target | Baseline (skill as written) | Fixed (learnings applied) | Root cause of the baseline miss |
|---|---|---|---|
| lo_stg_txn_line | PASS 3,249 | PASS 3,249 | (fixed pass: discount NULL pass-through, first attempt wrongly COALESCEd it to 0; caught by validation) |
| lo_stg_redemption | PASS 229 | PASS 229 | |
| lo_stg_coupon | **FAIL 1,197 vs 566** (+631 history rows re-appended) | PASS 566 | **Test-agent conversion bug**: the Normalizer branch carried no txn watermark or status filter. The skill has no rule that every branch fed by the same source must carry the source filters (L-04). Kept as-is in the baseline. |
| lo_member_masked | PASS 600 | PASS 600 | |
| lo_points_ledger | PASS 3,477 | PASS 3,477 | The .xx5 boundary rows pass in the baseline only because the staging table is DECIMAL. See L-13. |
| lo_member_tier | PASS 600 | PASS 600 | |
| lo_tier_top_spenders | **FAIL 8 vs 9** (rank-2 tie dropped) | PASS 9 | **Skill rule**: Step 4.7 says "at most N rows" and recommends `ROW_NUMBER() <= N`. The reference assumes CDI Rank keeps ties (assumption, L-01). |
| lo_points_expiry | PASS 511 | PASS 511 | |
| lo_fraud_flag | PASS 229 | PASS 229 | |
| dim_member | PASS 742 | PASS 742 | Self-read plus overwrite of `dim_member` in one run worked on serverless (no change needed). |
| lo_member_summary | PASS 600 | PASS 600 | |
| **Total** | **9 / 11** | **11 / 11** | |

Validation is strict on all of these (`validate_strict.py`), and the fixed run is 11/11 on it. Two things are **not** caught
by any validation in this test:
- **Watermark not advanced in the baseline.** After the baseline run `lo_watermark` still holds `2026-10-31 00:00:00`, so the
  next run would re-ingest the whole increment. The fixed run advanced it to `2026-12-06 14:56:31`. A second-run test was not executed.
- **Decision and error paths.** The baseline has no Decision, so it runs the earn and expiry tasks even when the load writes nothing.
  The fixed pass was exercised by an accidental m1 failure (Ignore path; see L-09). Custom error handling was not forced.

### Run ids

- Final fixed job (14 tasks: 12 executed, 2 conditional branches EXCLUDED as designed): **`875895720454064`**, `SUCCESS`, 11/11 strict.
- Baseline job (7 tasks): **`456953741086495`**, `SUCCESS` job, 9/11.
- Earlier fixed runs during iteration (superseded): `873214644201664` (m1 failed on a duplicate column in my coupon SQL), `917058593099477` (9/11: discount-NULL and coupon member-key bugs in my fixed spec), `858333201083544` (11/11 on the non-strict validator, before the final re-run).

---

## 3. Learnings

Each item: **evidence**, **fix**, **proposed SKILL.md change**. Section names refer to the current SKILL.md. The IDMC-specific
gaps are collected in section 4 (the requested "IDMC/CDI gaps in the skill").

### L-01 Rank Top-N drops ties at the cutoff (baseline FAIL)
- **Evidence.** `lo_tier_top_spenders`: the expected output has 9 rows, the baseline has 8. Missing: `M01034 PLATINUM 9999.00 rank 2`
  (tied with `M01013` at rank 2). The baseline used Step 4.7's recipe, `ROW_NUMBER() <= 2 ORDER BY spend DESC, member_id`.
- **Fix.** Keep every row with `RANK() <= N` within the group, and output `RANK()` as the rank index. The fixed spec does this (`RNK_TOP2`).
- **Proposed SKILL.md change.** Step 4.7 replace the sentence "the Rank transformation returns **at most N rows** per group ... Use `ROW_NUMBER() <= N`..." with:
  > Rank (Top/Bottom N): the Informatica/IDMC Rank returns every row whose rank is within N, ties included, and carries the
  > rank index (RANKINDEX). Headless: `RANK() OVER (PARTITION BY g ORDER BY k DESC) <= N`, with the same `RANK()` value as the
  > index. Use `ROW_NUMBER()` only for an explicit "first N rows" policy (Sorter + Filter by position).
  >
  > **Assumption to verify:** the tie behaviour above is my reading of the CDI/PowerCenter Rank help. It was not checked against
  > the product docs in this test. If your Rank really caps at N, keep the ROW_NUMBER form, and then the baseline is correct.

### L-02 The IDMC export is not read "the same way" as PowerCenter (Step 1)
- **Evidence.** Step 1's element table (SOURCE, TRANSFORMFIELD, CONNECTOR, INSTANCE, TABLEATTRIBUTE, GROUP, WORKLET) does not
  exist in CDI. The graph is in `links` (`from`/`fromPort`/`to`/`toPort`), ports carry `portType`, expressions live on ports,
  parameters are `IN_OUT` with `persistent`, and orchestration is in `.MTT` and `.TASKFLOW.xml`. The skill sentence "Informatica
  Cloud (CDI) exports are JSON with the same transformation types and semantics. Read them the same way" cannot be followed.
  The repo has no CDI sample. I reconstructed one (see the caveat above), so this learning includes a request for a real export.
- **Fix.** Add an IDMC section to Step 1 (the mapping table in section 4.1 below), and add a real CDI export as a sample.
- **Proposed SKILL.md change.** Step 1, replace the last procedure item with:
  > 6. Informatica Cloud / IDMC CDI export (`exportMetadata.v2.json` + `Explore/<project>/<folder>/`): read the mapping
  > `*.DTEMPLATE/mapping.json` (transformations, `ports` with `portType` INPUT/OUTPUT/VARIABLE/LOOKUP/RETURN, `links`,
  > `parameters`, `dynamicFieldRules`), `*.MTT` (in-out parameters, runtime environment, error handling), and `*.TASKFLOW.xml`.
  > Map them with the table in "IDMC/CDI gaps" (section 4.1). Do not treat the JSON as PowerCenter XML.

### L-03 In-out parameter with SETMAXVARIABLE: the write-back was never converted (baseline gap)
- **Evidence.** `$$LastRunTime` was read correctly (filter `txn_ts > wm_ts`), and the baseline's job had no write-back.
  After the baseline run `lo_watermark.last_run_ts` was still `2026-10-31 00:00:00`. The fixed job, after the Decision,
  advanced it to `2026-12-06 14:56:31`.
- **Fix.** Read through `env_config` (python) from the watermark table. Write back with a `sql` MERGE task after the mapping
  task succeeds, using GREATEST so it never moves backwards: `WHEN MATCHED AND s.mx > t.last_run_ts THEN UPDATE`. The
  fixed job's `upd_watermark` task uses this.
- **Proposed SKILL.md change.** Step 6, replace "`SETMAXVARIABLE / SETMAXVARIABLE`: MANUAL" with:
  > **In-out / persistent mapping variables** (`$$LastRunTime`, `SETMAXVARIABLE`, `SETVARIABLE` with persistence): read side =
  > `env_config` python over the watermark table (`process_name`, `last_run_ts`); filter the source with it. Write side = a Lakeflow
  > `sql` task after the mapping task, run_if ALL_SUCCESS (or after the Decision branch), `MERGE ... WHEN MATCHED AND s.mx > t.v
  > THEN UPDATE`, so the value only moves forward. Without the write side the next run re-reads the increment: a single-run validation
  > cannot see this, so test two runs.

### L-04 Every branch fed by one source must carry that source's filters (baseline FAIL, my bug, skill gap)
- **Evidence.** `lo_stg_coupon` baseline: 1,197 rows vs 566. The Normalizer (stack) branch read the whole source with no
  `txn_ts > watermark` or status filter, so the 631 history coupons were re-appended. The redemption branch had its filter, so it passed.
- **Fix.** Filter at the source or just after it, before the fan-out. In the fixed spec the coupon branch filters on
  `txn_ts > wm_ts AND txn_status IN (...)` (`fil_cp`).
- **Proposed SKILL.md change.** Step 2, add a row to the table:
  > | Normalizer / Hierarchy Parser / any operator that fans one source into several targets | Each branch is a separate path. Put the source Filter (SQ Source Filter, mapping filters, `$$` watermark, status) **upstream of the fan-out**, or repeat it on every branch. A branch without it reloads history. |

### L-05 Transformations with no Designer entry (baseline used sql or MANUAL; all validated)
- **Evidence.** Hierarchy Parser, Structure Parser, Hierarchy Builder, Web Services Consumer, and the dynamic field rule
  `prefix_*` have no row in Step 2 or in the template table. The baseline converted them as: Hierarchy Parser = `sql` `explode`
  with `LATERAL VIEW`; Structure Parser = prepare `get_json_object` (malformed JSON gives NULL, which matched the reference);
  Hierarchy Builder = `sql` `to_json(named_struct(...))` with `array_sort(collect_list())`; Web Services = MANUAL, with the mock
  table `tier_api_mock` used in the test; dynamic field rule = expanded by hand from the conversion-time schema.
- **Fix.** Add rows to Step 2 (below). The dynamic rule is only correct for the schema known at conversion time. A new string
  column arriving later is not renamed.
- **Proposed SKILL.md change.** Step 2, add these rows:
  > | Hierarchy Parser (JSON member > children > grandchildren) | `sql` with `explode` / `LATERAL VIEW`, one `sql` per output group. Apply the **source Filter before** the explode. |
  > | Structure Parser (string column holding JSON) | `prepare`: `get_json_object(col, '$.field')`; malformed JSON becomes NULL (matches the source) |
  > | Hierarchy Builder (flat rows to nested JSON per key) | `sql`: `to_json(named_struct(...))` over `GROUP BY key`, with `array_sort(collect_list(...))` for lists |
  > | Web Services Consumer / REST call | MANUAL. Use a mock table with the same columns for testing; say so in the note |
  > | Dynamic field rule (`include all <type> fields, rename prefix_*`) | No dynamic equivalent. Expand the field list at conversion time into an explicit `prepare` rename. Say in the note that new columns are not picked up. |

### L-06 Taskflow input parameter passed to mapping tasks (baseline: hard-coded literal)
- **Evidence.** `p_as_of` (taskflow input, default 2026-12-07) reached `$$AS_OF` in four mapping tasks. The baseline hard-coded the literal in
  the Designer files. The fixed job gives it to `set_run_control` (a `sql_task` with `parameters: {"p_as_of": "2026-12-07"}`), which writes
  `lo_run_control`. The Designer files read it with scalar subqueries (`SELECT MAX(as_of) FROM lo_run_control`). Also:
  `runs/submit` rejects a top-level `parameters` block (`Warning: unknown field: parameters`), and `sql_task` rejects inline `query`
  text ("SQL entity could not be found"). Use a workspace SQL file, or a saved query.
- **Proposed SKILL.md change.** Step 8, add a row:
  > | Taskflow / workflow **input parameter** | Lakeflow job parameter, passed to a `sql_task` with `parameters` (file-based SQL: `:p_as_of`), which writes a run-control table. Designer files read that table (`SELECT MAX(...) FROM run_control`, or `env_config`). Never bake the literal into the Designer file. |

### L-07 AS_OF literals in Designer files (operator cost of the fix)
- **Evidence.** A literal `DATE'2026-12-07'` in a `filter` cannot take a runtime value. The fix changed `fil_12m` from a
  `filter` to a `sql` (filter -1, sql +1 in m_LO_TIER_REQUAL). Operator counts per file are in section 5.
- **Fix/SKILL change.** Add to Step 8's new row: "A runtime value used in a Filter needs a `sql` node (scalar subquery) or an env_config cross join; the Filter operator takes only literals." Accept the one extra `sql`.

### L-08 Decision on a task output count (`$mt.output.Success_Target_Rows > 0`) (baseline gap)
- **Evidence.** The baseline had no Decision, so it always ran earn and expiry. The fixed job: `publish_counts` (python, sets
  `dbutils.jobs.taskValues` key `success_target_rows`), then `condition_task` `GREATER_THAN` `{{tasks.publish_counts.values.success_target_rows}}` `0`.
  `depends_on` with `outcome: "true"` for the mapping tasks, and `outcome: "false"` for the Jump / Notification branch. Verified: run `875895720454064`
  took the true branch (notify_skip EXCLUDED).
- **Caveat.** A `sql_task` cannot set a task value, so the publisher must be a python task. The count is "rows after the watermark
  in force", an approximation of CDI's `Success_Target_Rows` (rows the mapping wrote).
- **Proposed SKILL.md change.** Step 8, replace the Decision row:
  > | **Decision** task on a task output field (`$task.output.Success_Target_Rows > 0`) | A python task publishes the field with `dbutils.jobs.taskValues.set(key=..., value=...)` (SQL tasks cannot). Then `condition_task` (`op` GREATER_THAN, `left` `{{tasks.<t>.values.<key>}}`, `right` `0`). Downstream: `depends_on` with `outcome: "true"` / `"false"`. |

### L-09 Error handling: On Error Ignore / Custom error handling (baseline gap; partly verified)
- **Evidence.** The baseline's only rule is ALL_SUCCESS. In the fixed job, `publish_counts` runs with `run_if: ALL_DONE`, so the
  "On Error: Ignore" on `mt_load_events` continues the taskflow. An accidental m1 failure (`AMBIGUOUS_REFERENCE`, a bug in my coupon SQL)
  showed exactly that: downstream ran, and the Decision read an empty count. Custom error handling (`mt_points_expiry`) became
  `cmd_log_error` (`sql` insert, `run_if: AT_LEAST_ONE_FAILED`). Its failure path was **not forced**, so it is unverified.
- **Harness note.** The shared `run_job.py` and `run_designer.py` print only "Workload failed, see run output". The patched `runx.py`
  polls and prints each child task's `error` (L-18).
- **Proposed SKILL.md change.** Step 8, add rows:
  > | Task "On Error: Ignore" | the task's failure is not fatal: downstream tasks use `run_if: ALL_DONE` (or `AT_LEAST_ONE_FAILED` for the error branch) |
  > | Task "On Error: Custom error handling" / error step | a `sql` (or python) task after the failed task, `run_if: AT_LEAST_ONE_FAILED`; it logs and/or cleans up |
  > | Session/mapping error threshold (stop on N errors) | Guardrails or a row-count check in the post-task, not an automatic equivalent |

### L-10 Jump, Wait, Command, Notification (baseline gap)
- **Jump** (forward, skip): a `condition_task` outcome branch. The skipped tasks are the true-branch tasks, and the jump target
  is the false-branch task. Verified. A backward Jump (retry loop) cannot be expressed as a DAG: convert it to a job retry (`max_retries`) and say so.
- **Wait** (fan-in to a barrier): no task. `depends_on` on every awaited task is the wait. Verified (`cmd_touch_done` waits for m7 and m6).
- **Command** (shell `touch`, `echo >>`): no shell task in Lakeflow. Use a notebook (`dbutils.fs.put` on the volume) and mark it
  "replaces a shell command; check the path". Verified (`touch_done`).
- **Notification** (email step): job `email_notifications` on success/failure, plus a log/notify notebook on the branch. Verified.
- **Proposed SKILL.md change.** Step 8, add rows:
  > | Jump (forward) | `condition_task` outcome branch; the skipped tasks get `depends_on` with `outcome`. Backward Jump: job retry, and say so. |
  > | Wait (join / barrier) | `depends_on` on all awaited tasks, no extra task |
  > | Command task (shell) | notebook task (`dbutils.fs` / `subprocess` flagged MANUAL). Paths must be volume paths. |
  > | Notification step | job `email_notifications` (`on_success`, `on_failure`) |

### L-11 Subtaskflow: flatten or Run Job (decision)
- **Decision (in the fixed job).** Flattened. `stf_TIER_AND_SUMMARY` is used once, it needs the same `p_as_of` run control, and
  it has no independent schedule. The alternative is a `run_job_task` pointing at a separate job (it then needs its own parameters).
- **Proposed SKILL.md change.** Step 8, add:
  > | Subtaskflow / nested taskflow | Flatten into the same job when it is used once and needs the parent's parameters. Use a `run_job_task` to a separate job when it is reused by several taskflows or runs on its own schedule. Say which. |

### L-12 File-listener start (not exercised)
- **Evidence.** `runs/submit` cannot carry a `trigger`. The IDMC File Listener becomes a `file_arrival` trigger on the volume path.
  `designer/job_create_extras.json` holds the trigger for `jobs create` / `reset`. It was **not** applied or tested.
- **Proposed SKILL.md change.** Step 8, the file-watch row, add: "File Listener (directory, pattern, on arrival) = `trigger.file_arrival.url` on the volume directory, applied with `jobs create`/`reset` (it is not a `runs/submit` field). Pattern matching is not supported by file arrival: filter by name in the first task."

### L-13 JSON numerics are DOUBLE until cast (latent; the baseline hid it)
- **Evidence.** `read_files(format=>'json')` inferred `unit_price`, `discount_amt` as double and `qty` as bigint. The baseline computed
  `ROUND(qty * unit_price - disc, 2)` in double. The boundary rows (1.20 x 1.25 = 1.50 exact, ROUND HALF_UP = 2) passed in
  the baseline only because the staging column is DECIMAL and the double was cast on append. A pipeline with a DOUBLE target would fail the boundary case.
- **Fix.** Cast at read: `CAST(unit_price AS DECIMAL(12,2))`, `CAST(discount_amt AS DECIMAL(12,2))` before arithmetic (fixed pass).
- **Proposed SKILL.md change.** Step 4, add a rule:
  > 20. **JSON sources.** Every JSON number is DOUBLE after inference. Cast money and rate fields to `DECIMAL(p,s)` **before** any
  > arithmetic, not only before SUM (item 9). Test a `.x5` boundary whose exact product lands on `.5` (for example 1.20 x 1.25) against a target that is not DECIMAL.

### L-14 Lookup "Return any" is nondeterministic when ranges overlap (skill gap)
- **Evidence.** The campaign lookup is "Return any value". With overlapping windows the output depends on the cache order. The
  test data has non-overlapping windows (asserted in `expected.py`), so the fixed and baseline results agree. The skill's Step 2
  maps "Use First / Any" to `unique` with ASC, which is deterministic but not what "any" means.
- **Proposed SKILL.md change.** Step 2, lookup policy row: add "Return any: Informatica picks an arbitrary row. Convert to `unique` ordered by a stated key and state it, or assert that the match is unique (Guardrails Unique)."

### L-15 Joiner naming (checked, consistent)
- The skill's rule "Detail Outer = join left with left = master" was followed: `JNR_MASTER` (Detail Outer) was converted as `join left` with
  the masters on the left, and the 600 member rows, including those without spend, matched. No change proposed.

### L-16 Validation: timestamps compared at DATE grain (harness, and Step 10 gap)
- **Evidence.** `validate.py` casts timestamps to DATE before comparing, so `txn_ts` and `ledger_ts` differences within a day would pass. I
  wrote `validate_strict.py` (second-grain timestamps). On the final fixed state it passes 7/7 timestamp-bearing targets. The shared `validate.py` also gives 11/11.
- **Proposed SKILL.md change.** Step 10, the SQL: normalise `timestamp` as `DATE_FORMAT(CAST(x AS TIMESTAMP), 'yyyy-MM-dd HH:mm:ss')`, not `CAST(x AS DATE)`.

### L-17 Expected CSV with JSON inside a field (harness)
- **Evidence.** The summary JSON in the expected CSV is read back by `read_files` with Spark's default escape (backslash), not `""`
  doubling. This is the known gotcha in my memory notes. Writing `csv.writer(doublequote=False, escapechar='\\')` fixed it.
- **Proposed SKILL.md change.** Step 10: "When expected CSVs contain JSON, write them with a backslash escape (`escapechar`), or read with `escape => '"'`."

### L-18 Harness: failing task errors are hidden (shared tools)
- **Evidence.** `run_designer.py` and `run_job.py` show "Workload failed, see run output" and drop the child error. The `jobs submit`
  call fails before a run id exists. `runx.py` (my copy) submits with `--no-wait`, polls, and prints each task's error (`AMBIGUOUS_REFERENCE`, `PARSE_SYNTAX_ERROR`, and so on).
- **Proposed change:** the shared `run_job.py` / `run_designer.py` should use the same pattern. Not a SKILL.md change.

### L-19 Designer SQL: `LATERAL VIEW` must follow `CROSS JOIN` (my bug; a SQL note for the skill)
- **Evidence.** `FROM t LATERAL VIEW explode(...) x AS a CROSS JOIN env_config` fails with `PARSE_SYNTAX_ERROR near 'CROSS'`.
  Spark needs joins before the lateral views.
- **Proposed SKILL.md change.** Step 2 / Hierarchy Parser row: "Spark SQL: put every JOIN / CROSS JOIN before `LATERAL VIEW` clauses."

### L-20 Row-wise MIN/MAX in the FIFO query (found on review, not executed)
- **Evidence.** My first draft of the FIFO query used `MIN(GREATEST(...), points)` (two arguments to an aggregate). I fixed it to `LEAST` before the first run, so the failure was never executed. Treat it as a review finding.
- **Proposed SKILL.md change:** none. Noted for the sql window guidance: "Use `LEAST`/`GREATEST` for row-wise min/max."

### L-21 Self-join for a sliding 24h window (works; the skill does not cover it)
- **Evidence.** Fraud flag = self-join on member with `t1.redeem_ts BETWEEN t0.redeem_ts - INTERVAL 24 HOURS AND t0.redeem_ts`, then
  aggregate by redeem id. Results match the reference, including simultaneous redemptions. A variable-port version would be row-order
  dependent. The brief called this "row-order dependent"; the set-based self-join is not, so the variable-port form would have been the
  row-order-dependent variant.
- **Proposed SKILL.md change.** Step 4, item 18 (window frames): add "a sliding time window per key is a self-join with a range condition, then an aggregate (join_conditions with `INTERVAL`); no ordering needed."

### L-22 SCD2 with the target read in the same run (checked, no change)
- `m_LO_MEMBER_SCD2` reads `dim_member` and overwrites it in the same run. Both passes handled it, 742 rows, matched exactly.

### L-23 Sequence Generator order (checked; defined in the source, not by the engine)
- The brief's reference fixes the ledger order by (ts, txn, line, type, redeem id) and both passes use `ROW_NUMBER()` over those keys. CDI's Sequence has no defined order over a Union. Per Step 4.8, state the order and validate on it.

### L-24 Data Masking (checked)
- The IDMC `Data Masking` (email / phone / credit card) was converted to `prepare` formulas (the skill's Step 2 row). The formats were encoded to match the reference.
  This needs the exact masking format from the real CDI rule. The reconstruction uses the format in the mapping file.

### L-25 INITCAP (checked)
- The skill's documented `transform`-based expression reproduced IDMC INITCAP on `O'NEIL` / `MEYER-SCHMIDT` (validated, `lo_member_masked`).
  No change.

---

## 4. IDMC/CDI gaps in the skill

This section is the requested dedicated list. Each item names the SKILL.md section and gives text to add.

### 4.1 Export format (Step 1)

| IDMC / CDI asset | Skill's PowerCenter equivalent | Conversion |
|---|---|---|
| `exportMetadata.v2.json` (manifest) | the POWERMART `REPOSITORY/FOLDER` tree | inventory the assets; check every referenced mapping, mapplet, and taskflow is in the export |
| `*.DTEMPLATE/mapping.json` (`@3.0 mapping`) | `MAPPING` (`TRANSFORMATION`, `INSTANCE`, `CONNECTOR`) | `transformations` = `TRANSFORMATION`; `links` = `CONNECTOR`; `ports[].portType` = `TRANSFORMFIELD` `PORTTYPE`; `parameters` = `MAPPINGVARIABLE` |
| mapplet in `mapplets/` | `MAPPLET` | inline, `mplt_` prefix (as Step 2) |
| `*.MTT` mapping task | `SESSION` (overrides) | `inOutParameters` = persistent variables (L-03); `sessionOptions.errorHandling` = error behaviour (L-09); `runtimeEnvironment` = ignore (serverless) |
| `*.TASKFLOW.xml` | `WORKFLOW` + `WORKLET` | steps as in 4.3 |
| `connections/` | session connections | UC / Lakehouse Federation mapping |
| numbers | DECIMAL in POWERMART | JSON gives DOUBLE (L-13) |

- **Proposed SKILL.md change (Step 1, new subsection "IDMC / CDI export"):**
  > ### IDMC / CDI export (Informatica Intelligent Cloud Services)
  > Read `exportMetadata.v2.json` for the asset list. Mappings are `Explore/<project>/<folder>/mappings/*.DTEMPLATE/mapping.json`
  > (the zip's contents, unzipped). Ports carry `portType` (INPUT, OUTPUT, VARIABLE, LOOKUP, RETURN); expressions are on the port.
  > The graph is the `links` array, not element nesting. In-out parameters with `persistent: true` are the SETMAXVARIABLE
  > family (Step 6). Mapping tasks (`*.MTT`) hold the in-out values, the runtime environment and the error handling. Taskflows
  > (`*.TASKFLOW.xml`) hold steps (Step 8). A real CDI export must be checked against this layout before conversion: the
  > repo had none when this was written. Do not assume the POWERMART element names.

### 4.2 Transformations (Step 2)

Rows to add (these were the ones with no entry; the baseline's choices are in L-04 and L-05):

| CDI transformation | Designer | Note |
|---|---|---|
| Hierarchy Parser | `sql` explode per output group | filter before the explode |
| Structure Parser | `prepare` `get_json_object` | malformed JSON = NULL |
| Hierarchy Builder | `sql` `to_json(named_struct)` per key | `array_sort(collect_list)` |
| Web Services Consumer (REST) | MANUAL + mock | |
| Data Masking | `prepare` formulas | exact format from the rule |
| Normalizer (OCCURS n) | `sql` `stack(n, ...)` | filter every branch (L-04) |
| Lookup, multiple match "Return all" | `join` (duplicates kept) | document the fan-out |
| Lookup, "Report error" | `join` + uniqueness assertion | Guardrails Unique if available |
| Lookup, "Return any" | `unique` by a stated key | L-14 |
| Rank Top/Bottom N | `sql` `RANK() <= N` | L-01 |
| Joiner Detail Outer / Master Outer | `join` left, master on the left | as Step 2 (checked, L-15) |
| Dynamic field rule | expanded `prepare` rename at conversion time | L-05 |
| Sorter + row-order variable ports (keep latest) | `unique` ordered by the sort key | checked: matched |

### 4.3 Taskflow steps (Step 8)

| Taskflow step | Lakeflow | Verified |
|---|---|---|
| Start, End | none | |
| Task (mapping task) | notebook task | yes |
| Task On Error: Ignore | `run_if: ALL_DONE` downstream | partly (forced failure) |
| Task On Error: Custom | `sql` task `run_if: AT_LEAST_ONE_FAILED` | **no** (not forced) |
| Decision on an output field | python publisher + `condition_task` + `depends_on outcome` | yes |
| Jump (forward) | outcome branch | yes |
| Jump (backward) | job retry, or redesign | not tested |
| Subtaskflow | flatten or `run_job_task` | flatten, yes |
| Wait | `depends_on` fan-in | yes |
| Command | notebook | yes |
| Notification | `email_notifications` + notebook | yes |
| Input parameter | `sql_task` parameters to a run-control table | yes |
| File Listener | `file_arrival` trigger (job create) | **no** (not applied) |

- **Proposed SKILL.md change (Step 8, replace the single Decision row with this block):**
  > ### Taskflow steps
  > Start / End: nothing. Task: notebook task. Decision on a task output: a python task sets
  > `dbutils.jobs.taskValues`, then `condition_task`, then `depends_on` with `outcome`. Jump (forward): the same outcome branch.
  > Wait: `depends_on` fan-in. Command: a notebook (state the replaced command). Notification: `email_notifications` plus a
  > notebook. Subtaskflow: flatten (used once, same parameters) or `run_job_task` (reused). Input parameters: `sql_task` `parameters`
  > into a run-control table, read by the Designer files. File Listener: `trigger.file_arrival`, applied with `jobs create`, not in
  > `runs/submit`. On Error Ignore: `run_if: ALL_DONE`. Custom error handling: `sql` task `run_if: AT_LEAST_ONE_FAILED`.

---

## 5. Things the skill does not cover (container types, tasks, functions, recipes) and how I converted them

| Item | Converted as | Lakeflow object |
|---|---|---|
| Hierarchy Parser, Structure Parser, Hierarchy Builder | sql / prepare | `m_LO_EVENTS_FLATTEN` (`hp_line`, `hp_rd`, `nrm_coupon`), `m_LO_MEMBER_SUMMARY` (`summary_json`) |
| Web Services Consumer | MANUAL + mock table | `tier_api_mock` joined in `m_LO_MEMBER_SUMMARY` |
| Dynamic field rule | expanded `prepare` rename | `m_LO_MEMBER_MASKED` `tgt_masked` |
| Mapplet `mplt_STD_MEMBER` (shared by 2 mappings) | inlined twice with `mplt_` prefix | `mplt_std` in both (a UDO would be the alternative) |
| Taskflow input `p_as_of` | `lo_run_control` via `sql_task` parameters | `set_run_control` |
| Decision on `Success_Target_Rows` | `publish_counts` task value + condition | `dec_events_loaded` |
| Watermark write-back | `sql` MERGE | `upd_watermark` |
| Jump, Wait, Command, Notification | outcome branch, fan-in, notebook, email | `notify_skip`, `cmd_touch_done`, job notifications |
| Custom error handling on `mt_points_expiry` | `sql` insert, AT_LEAST_ONE_FAILED | `cmd_log_error` (not forced) |
| Subtaskflow `stf_TIER_AND_SUMMARY` | flattened into the job | m4, m7 |
| File listener start | **not applied**: `designer/job_create_extras.json` | `trigger.file_arrival` |

---

## 6. Operator counts (per Designer file; sql / python are the fallbacks)

| File | Nodes (base / fixed) | sql (base / fixed) | python (base / fixed) | Notes |
|---|---|---|---|---|
| m_LO_EVENTS_FLATTEN | 16 / 16 | 3 / 3 | 1 / 1 | `env_config` = watermark read; 3 sql = Hierarchy Parser x2 + Normalizer |
| m_LO_MEMBER_MASKED | 6 / 7 | 0 / 1 | 0 / 0 | fixed adds `as_of_mem` (run-control AS_OF) |
| m_LO_MEMBER_SCD2 | 16 / 16 | 3 / 3 | 0 / 0 | sql = new keys, expire, unchanged (anti join) |
| m_LO_MEMBER_SUMMARY | 12 / 12 | 1 / 1 | 0 / 0 | sql = Hierarchy Builder |
| m_LO_POINTS_EARN | 25 / 25 | 1 / 1 | 0 / 0 | sql = seq_ledger (Sequence) |
| m_LO_POINTS_EXPIRY | 14 / 14 | 2 / 2 | 0 / 0 | sql = FIFO window; expiry aggregate |
| m_LO_TIER_REQUAL | 17 / 17 | 1 / 2 | 0 / 0 | fixed: `fil_12m` filter became sql (L-07); `rnk_top2` RANK fix |
| **Total** | 106 / 107 | **11 / 13** | **1 / 1** | |

Fallbacks are only the ones the skill does not cover (L-05). Visual operators cover the rest.

---

## 7. Changes to the generator and templates

**None.** `designer_gen.py` and `designer_templates.json` are unchanged (checked against the repo). `tools/skill_v2/` is the
unpatched copy used for the baseline, and `tools/fixed_gen/` is an identical copy used for the fixed pass. All fixes are in the specs
(`tools/build_specs.py`) and in the job (`tools/build_job.py`).

---

## 8. Files

- `source/`: reconstructed IDMC export (see caveat). Generated by `tools/gen_source.py`.
- `data/`: synthetic inputs (`tools/gen_data.py`); `data/hist/` = pre-run staging.
- `expected/`: target expectations (`tools/expected.py`, reads `data/` only, source semantics).
- `baseline/`: skill as written (`*.spec.json`, `*.designer.ipynb`, `job.json`). Job `456953741086495`, 9/11.
- `designer/`: fixed pass (`*.spec.json`, `*.designer.ipynb`, `job.json`, `job_create_extras.json` for the file trigger). Job `875895720454064`, 11/11.
- `tools/`: generators, reset/setup SQL, `build_all.sh`, `build_job.py`, `helpers/` (publish_counts, notify_skip, touch_done, SQL files), `runx.py`, `validate_strict.py`.
  Copies (not edited) of the shared tools: `run_sql.py`, `run_job.py`, `run_designer.py`, `validate.py`.
- Workspace: `/Users/daphne.koch@databricks.com/migration_skill_tests/complex_2026_12/infa_03_idmc_loyalty/{baseline,fixed,helpers}`
  (the fixed notebooks live in the workspace folder `fixed`; the local folder is `designer/`).

## 9. Not done / open

- No real CDI export to compare the layout against (L-02).
- The Rank tie behaviour is an assumption (L-01).
- The second-run watermark test, the Decision false branch executed with an empty load, forced custom error handling, and the file-arrival trigger were not run.
- Web Services Consumer (REST) was not converted, only mocked.
- Designer notes are brief: one `readme` cell per file (mapping name, pass label) and per-operator `desc`. There is no full lineage note in each file, as Step 11 asks for. The IDMC mapping and its taskflow are described in section 1.
