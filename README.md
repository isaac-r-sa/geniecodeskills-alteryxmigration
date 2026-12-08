# GenieCodeSkills — Alteryx Migration

A set of [Databricks Genie Code](https://docs.databricks.com/aws/en/genie-code/skills) agent skills for migrating Alteryx Designer workflows onto Databricks. Each skill is a self-contained `SKILL.md` (plus supporting files) under `Skills/`.

## Skills


| Skill folder                       | Name                                           | Description                                                                                                                                                                                                                                                                                                                         |
| ---------------------------------- | ---------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `Skills/alteryxToPythonSpark`      | **Alteryx Migration to PySpark on Databricks** | Converts Alteryx workflows (`.yxmd`, `.yxmc`, `.yxwz`) into Python / PySpark notebooks following a medallion (bronze / silver / gold) layout, with mandatory output validation against an expected result file.                                                                                                                     |
| `Skills/alteryxToLakeflowDesigner` | **alteryx-to-vdp** | Converts Alteryx workflows into Databricks **Lakeflow Designer** (Visual Data Prep ETL) pipelines. Maps the full Alteryx tool palette to the current VDP operators (Source, Output, Prepare, Select, Aggregate, Combine, Filter, Join, Pivot, Sort, SQL, Python, AI Function, Notifications, Guardrails, Inline UDO, etc.), writes output to a Unity Catalog Delta table and/or a CSV, Excel or JSON file as the user chooses, and generates a Markdown documentation file per workflow. Details for the newer operators (incl. Multi-Row Formula, Geospatial, Join 4.0 `match_case`) are in [`new-operators-reference.md`](Skills/alteryxToLakeflowDesigner/new-operators-reference.md); `designer_gen.py` builds files headless with the verified templates. See [`Skills/alteryxToLakeflowDesigner/Samples/`](Skills/alteryxToLakeflowDesigner/Samples/) for end-to-end conversion examples. |
| `Skills/alteryxToDatabricksSdp`    | **alteryx-to-databricks-sdp**                  | Converts Alteryx workflows into a runnable Databricks **Lakeflow Spark Declarative Pipeline (SDP)** expressed in pure SQL. Emits `CREATE OR REFRESH STREAMING TABLE` / `MATERIALIZED VIEW` files in bronze/silver/gold layers plus a `MANUAL_STEPS.md` for anything that can't be auto-converted.                                   |


## Other platforms (`OtherPlatforms/`)

Skills for migrating non-Alteryx tools to Lakeflow Designer live in a separate top-level folder, so they are not mixed with the Alteryx skills:

| Skill folder | Name | Description |
| --- | --- | --- |
| `OtherPlatforms/informaticaToLakeflowDesigner` | **informatica-to-vdp** | Converts Informatica PowerCenter mappings (POWERMART XML) and IDMC CDI exports (mapping JSON, mapping tasks, taskflows) into native **Lakeflow Designer** pipelines (`.designer.ipynb`). Converts the containers too (shared folders + shortcuts, nested mapplets, nested worklets, reusable sessions, Decision/Event/Command/Email/Timer tasks, IDMC taskflow steps, cross-workflow dependencies, persistent watermarks) into Lakeflow Jobs. Ships `designer_gen.py` v2.1 (UI-captured templates: Prepare 3, Filter 3, Join 4, Aggregate 2, Combine 2, Unique, Sort, Output 4 merge, Python 2, inline custom operators; spec checks) and 9 tested samples, incl. three Dec-2026 workflows with 35 targets row-for-row (GL month close, supply-chain replenishment with a dynamic lookup cache, IDMC loyalty taskflow). |
| `OtherPlatforms/dataikuToLakeflowDesigner` | **dataiku-to-vdp** | Converts Dataiku DSS project exports (datasets, recipes + payloads, variables, scenarios, flow zones, shared datasets, applications, plugins) into native **Lakeflow Designer** pipelines (`.designer.ipynb`) and Lakeflow Jobs. Same `designer_gen.py` v2.1 as the Informatica skill and 8 tested samples, incl. three Dec-2026 projects with 53 targets row-for-row (demand planning with partitions and scenarios, returns fraud with fuzzy/geo joins and a plugin, CRM + campaign analytics across two projects). |

What changed in Dec 2026 and how to test or extend these skills: [`OtherPlatforms/CHANGELOG_2026-12.md`](OtherPlatforms/CHANGELOG_2026-12.md) and [`OtherPlatforms/HOWTO.md`](OtherPlatforms/HOWTO.md).


## Installing to the Genie Code skills folder

Genie Code looks for skills in one of two workspace folders:

- **Personal (just you):** `/Workspace/Users/<your-email>/.assistant/skills/`
- **Shared (whole workspace):** `/Workspace/.assistant/skills/`

Each skill must live in its own subfolder containing a `SKILL.md` at the root, e.g. `…/.assistant/skills/alteryx-to-vdp/SKILL.md`.

You can install via the Databricks CLI, a Git folder, or the UI.

### Option 1 — Databricks CLI (recommended)

Authenticate once, then import each skill folder:

```bash
# Authenticate (one-time)
databricks auth login --host https://<your-workspace>.cloud.databricks.com

# Pick a destination root
DEST=/Users/$(databricks current-user me | jq -r .userName)/.assistant/skills
# or for a shared install:
# DEST=/.assistant/skills

# Import the Alteryx skills
for skill in alteryxToPythonSpark alteryxToLakeflowDesigner alteryxToDatabricksSdp; do
  databricks workspace import-dir "Skills/$skill" "$DEST/$skill" --overwrite
done

# Optional: Informatica and Dataiku skills
for skill in informaticaToLakeflowDesigner dataikuToLakeflowDesigner; do
  databricks workspace import-dir "OtherPlatforms/$skill" "$DEST/$skill" --overwrite
done
```

### Option 2 — Databricks Git folder

1. In the Databricks UI: **Workspace → Users → **** → .assistant → skills**, create the `.assistant/skills` path if it does not exist.
2. From the Databricks UI, **Add → Git folder** and clone this repo into a scratch location (e.g. `/Workspace/Users/<you>/repos/GenieCodeSkills_AlteryxMigration`).
3. Move (or symlink/copy) each subdirectory under `Skills/` (and, if needed, `OtherPlatforms/`) into `…/.assistant/skills/`. Genie Code will pick up changes automatically when you next open the panel.

### Option 3 — UI upload

1. In the Genie Code panel, click **Settings → Open skills folder**. Databricks opens `/Workspace/Users/<you>/.assistant/skills/` (or the shared folder).
2. For each skill in this repo, create a subfolder with the same name and drag-and-drop its `SKILL.md` (plus any subdirectories) into the workspace folder.

### Verify the install

In a Genie Code chat (Agent mode), type `@` — the three skills should appear in the autocomplete list. You can also invoke one directly, e.g. `@alteryx-to-vdp convert this workflow …`.

## Feedback

For feedback, bug reports, or feature requests, reach out to:

- Isaac Rahnema — [isaac.r@databricks.com](mailto:isaac.r@databricks.com)
- Daphne Koch — [daphne.koch@databricks.com](mailto:daphne.koch@databricks.com)

