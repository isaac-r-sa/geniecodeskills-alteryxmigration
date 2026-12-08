# Sample 06: wf_RETAIL_EDW_NIGHTLY (containers + interdependent mappings)

A synthetic but realistic PowerCenter export (`wf_RETAIL_EDW_NIGHTLY.xml`, 256 KB) built to stress the
informatica-to-vdp skill: two folders, shortcuts, nested mapplets, worklets (one nested), a reusable session used by
two workflows, an Event Wait / indicator-file dependency between the workflows, and four mappings that read each
other's targets.

```
EDW_SHARED (shared folder)                 EDW_RETAIL
  MPLT_STD_CUSTOMER ── contains ─┐           SHORTCUT -> CUSTOMERS, EXP_R_AUDIT, MPLT_STD_CODE, MPLT_STD_CUSTOMER
  MPLT_STD_CODE  <───────────────┘           wf_RETAIL_EDW_NIGHTLY
  EXP_R_AUDIT (reusable Expression)            Start -> evt_WAIT_ERP_EXTRACT (file watch)
                                                 -> wklt_STAGE_AND_DIMS [ s_m_STG_SALES || s_m_DIM_CUSTOMER_SCD1 ]
                                                 -> dec_DQ_GATE --TRUE--> wklt_FACTS [ s_m_FACT_SALES -> wklt_MARTS [ s_m_AGG_STORE_KPI* ] ]
                                                              \--FALSE-> eml_DQ_FAILED
                                                 -> cmd_TOUCH_DONE (writes edw_nightly.done)
                                             wf_RETAIL_MONTH_CLOSE
                                               Start -> evt_WAIT_NIGHTLY (edw_nightly.done) -> s_m_AGG_STORE_KPI* -> asg_SET_CLOSE_FLAG
                                             * = the same reusable session
```

| Mapping | Reads | Writes | Highlights |
|---|---|---|---|
| m_STG_SALES | 3 order feeds, order lines, product versions, FX rates | STG_SALES_LINE, ERR_SALES_LINE (4 instances) | Union (3 groups), Master Outer, session SQL override, range Lookup + Use Last Value via override ORDER BY, 4 chained unconnected `:LKP` calls, nested mapplet, Router with 4 overlapping error groups + DEFAULT, SETMAXVARIABLE |
| m_DIM_CUSTOMER_SCD1 | CUSTOMERS (shortcut), DIM_CUSTOMER (lookup on the target) | DIM_CUSTOMER (Update else Insert), CUSTOMER_PROFILE | mapplet with nested mapplet, INITCAP, REPLACESTR, MD5, Sequence on the insert path (persisted Current Value) |
| m_FACT_SALES | STG_SALES_LINE + DIM_CUSTOMER (from the two mappings above) | FACT_SALES, AGG_CUSTOMER_MONTH, TOP_PRODUCTS_MONTH | Sorter + row-order-dependent variable ports, Sequence, sorted Aggregator (conditional aggregates, MEDIAN, last-row pass-through), Rank top 3 |
| m_AGG_STORE_KPI | FACT_SALES (from m_FACT_SALES) | STORE_QUARTER_KPI, STORE_WATCHLIST | Normalizer OCCURS 4 with GCID, Full Outer join, DECODE(TRUE …), Rank bottom 2 |

## Result

| Run | Generator / skill | Targets matching row-for-row |
|---|---|---|
| Baseline (`tools/build_baseline.py`) | skill + generator of 2026-11-02 (1.0.0 operators) | **6/9**: INITCAP (40 rows), MEDIAN as DOUBLE (59 rows), decimal division order (1 row) |
| v2 (`designer/*.designer.ipynb`, `tools/build_v2.py`) | updated skill + generator (Prepare 3, Filter 3, Join 4, Unique, Aggregate 2, Combine 2, Select 3, Output 4 merge, inline custom operator) | **9/9** (4,740 + 2,834 + 500 + 500 + 4,740 + 1,595 + 180 + 44 + 31 rows) |

Both runs executed the four Designer files as one Lakeflow Job (`tools/run_workflow.py`): staging and dimension in
parallel, then fact, then KPI, the same order as the PowerCenter workflow.

## Re-run it

```bash
cd tools
python3 gen_data.py            # ../data/*.csv (deterministic seed)
python3 gen_xml.py             # ../wf_RETAIL_EDW_NIGHTLY.xml + .par
python3 expected.py            # ../expected/*.csv: independent plain-Python reference with PowerCenter semantics
# upload ../data and ../expected to /Volumes/<cat>/<schema>/raw/{src,expected}, then run load_sources.sql
python3 build_v2.py            # ../designer/*.designer.ipynb (uses ../../../designer_gen.py)
# import the 4 files, reset DIM_CUSTOMER from src_dim_customer, run_workflow.py <workspace folder>, validate.py
```
Catalog/schema/warehouse names in the tools point at the test workspace; change them for yours.
