# Delivery in flight in parallel agent practice: code and records

This repository holds the code, the rules locked before each round, the public records, the analyses and the paper
drafts of a study on parallel practice of self-improving agents on Terminal-Bench 2.0. When one of several parallel
attempts at the same task succeeds and a note is written from it, should the note reach the attempts that are still
working?

The main result, as written in the paper: on two configurations chosen after earlier results had been seen, the peers
still working when the note was ready were split at random inside their group; of 117 randomized peers, those assigned
to receive the note with their next request were right 38 percentage points more often by the native grade (96.0%
against 58.2%), and their time from the note to the end of their attempt was 0.35 times as long. On whole groups of
eight attempts, two rounds with tests fixed in advance detected no difference. Whether the effect holds on
configurations chosen by a rule committed in advance could not be tested: a screen selected none of 14 new points.
A second screen, with Muse Ember as Actor and Writer and the Checker unchanged, selected one of 43; two were needed.

## Where to start

- `paper_draft_v4_20261202/`: the current draft. The sections are in English (`INTRO_ABSTRACT.en.md`, `METHOD.en.md`,
  `RESULTS.en.md`, `SYSTEM_AND_LIMITS.en.md`, `RELATED_WORK.en.md`, `APPENDIX.en.md`); the outline, the review record
  and the provenance notes at the end of each file are in Chinese. Relative links such as `../rsi_fline_result_v1_20261128/`
  point to directories of this repository.
- Each round has a design, a run package (code, locks, authorization files) and a result directory (summary, addenda,
  `ANALYSIS.json`, locked public records). The paper calls the rounds 1 to 7; the directory names use the letters B to H.

| Paper | Directories |
|---|---|
| Round 1 | `rsi_bline_design_v2_20261118`, `rsi_bline_v2_20261118`, `rsi_bline_v2_result_v1_20261121`; screens `task_screen_bline_v2_result_v1_20261118`, `task_screen_bline_v2b_result_v1_20261119` |
| Round 2 | `rsi_cline_design_v1_20261123`, `rsi_cline_design_v2_20261124`, `rsi_cline_design_v2b_20261124`, `rsi_cline_v1_20261123` to `rsi_cline_v4_20261124`, results `rsi_cline_probe_result_v1_20261123`, `rsi_cline_eig_result_v1_20261124`, `rsi_cline_probe2_result_v1_20261124`, `rsi_cline_reprobe_result_v1_20261124`, `rsi_cline_lste_result_v1_20261125` |
| Round 3 | `rsi_dline_design_v1_20261125`, `rsi_dline_v1_20261125`, `rsi_dline_result_v1_20261126` |
| Round 4 | `rsi_eline_design_v1_20261127`, `rsi_eline_v1_20261127`, `rsi_eline_result_v1_20261127` |
| Round 5 | `rsi_fline_design_v1_20261127`, `rsi_fline_v1_20261127`, `rsi_fline_result_v1_20261128` |
| Round 6 | `rsi_gline_design_v1_20261129`, `rsi_gline_v1_20261129`, `rsi_gline_result_v1_20261201`, `ppc_workdir_control_v1_20261201` |
| Round 7 | `rsi_hline_design_v1_20261202`, `rsi_hline_v2_20261202`, trial `rsi_hline_trial_result_v1_20261202`, result `rsi_hline_result_v1_20261204` |
| System-level cells (the port of RSIAgent) | `rsi_original_v1_20261109`, `rsi_ours_v1_20261109`, `rsi_ladder_v2_20261110`, `rsi_ladder_v3_20261113`, results `rsi_ladder_low_sched_first9_20261111`, `rsi_ladder_xhigh_trial_result_v2_20261113`, `rsi_ladder_v3_low_sched_result_v1_20261115`, `rsi_ladder_v3_max_sparql_result_v1_20261118` |
| Checker comparison | `checker_compare_design_v1_20261125`, `rsi_checker_compare_v1_20261125`, `checker_compare_result_v1_20261125` |

The `*_check_*` directories hold the outside reviews of each round (by other models, read-only) and how each point
was checked.

## What is not here

- The tasks themselves: no task statements, tests or reference solutions. Get Terminal-Bench 2.0 from its authors.
- Model conversations, model reasoning, attempt traces and the text of the notes the Writer produced. The public
  records list what was delivered and when, how each attempt ended and the digests of the notes, not their content.
- Request ledgers, runtime logs, container snapshots and any key.

## About the code

The run packages import one another by directory name, so other directories of the original working tree that the
code imports are included with their top-level Python and TOML files only; many of them belong to earlier work and
are here only to keep the imports complete. The code was written for one machine (a local Docker virtual machine,
model access through local endpoints) and is not packaged to run elsewhere as it is. Paths in some files are those of
that machine.

Most records were written in Chinese. `public_release_v2_20261204/build.py` is the script that selected and scanned
these files; `MANIFEST.json` in that directory lists them (`public_release_v1_20261202/` holds the first release's).

## License

Code (`.py`, `.toml`, `.sh`) is under the MIT License (`LICENSE`). Records, analyses, figures and paper drafts are
under CC BY 4.0 (`LICENSE-DOCS.md`).
