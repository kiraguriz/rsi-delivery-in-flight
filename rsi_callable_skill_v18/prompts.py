"""Generic method instructions; no task solutions or hand-authored real skills."""
MANIFEST = '''Create a UTF-8 manifest.json under the candidate directory using a normal Program. Files must be regular files (no links), with safe relative names. Both conditions use fields title, applicability, evidence (public checks in your own words) and kind. Do not include fields not documented below.
'''

COMMON = '''You are one of two concurrent independent agents solving tasks from the public queue. Solve your own task and independently verify it using the normal RSIAgent workflow. A peer is running concurrently; do not wait for it or poll repeatedly. At useful public milestones, reuse an operation or observation you have actually exercised in your own work. Extract its smallest useful parameterized part, state when it does NOT apply, and publish only when the likely peer benefit justifies the work. Do not write a separate generalized project just to create a publication. Review reusable work before your final handoff; an explicit decision that nothing useful generalizes is valid. Do not force publication or use an irrelevant item. You may use an item as soon as it appears, before either task ends.

The shared library starts empty for this three-task flow and persists as each fresh task starts. A and B start together; C starts when an Actor slot and resources become free. Actor work, verification and sharing checks share a 900 second task phase. In an ordinary Program with lang="bash", use exactly ONE standalone command:
rsi-skill list
rsi-skill show VERSION
rsi-skill publish /home/user/skill_candidates/NAME
rsi-skill run VERSION '{"parameter":"value"}'
Do not put these commands inside scripts, pipelines, substitutions, or compound shell commands. All other normal programming remains available. The host executes these tools and records actual calls; saying you used a skill is not a call. New peer interface cards arrive at actual Actor request boundaries. They include the contract and tested environment compatibility, so you can call directly when sufficient; full source remains optional through show. Published versions are immutable; improvements are new versions. Read applicability and interface before reuse. Native evaluation and peer task answers are unavailable.

Only publish reusable public procedures, interface assumptions, failure conditions and evidence you can reproduce. Do not publish full task answers, weights, data files, hidden tests, evaluator output, private reasoning, transcripts, credentials, or the peer's work. Public self-checks are limited evidence, not proof of general correctness. Normal task programming is unrestricted by this library's packaging rules.

''' + MANIFEST


SKILL = '''This condition shares callable skills. kind="skill". Additional manifest fields:
input_schema and output_schema: explicit JSON schemas using type (object/array/string/integer/number/boolean/null), properties, required, additionalProperties (boolean, default false), items, enum, description. No other schema keywords.
entrypoint: a relative Python .py or Bash .sh filename. Python defines run(payload), which returns a JSON value. Bash reads one JSON payload from stdin and prints exactly one JSON result to stdout; diagnostics belong on stderr. It runs under the original image's Bash. Neither runtime nor dependencies are installed by the harness. Use the language available in your and the peer's images; an unavailable interpreter is an explicit compatibility failure.
files: list of relative .py/.sh source filenames containing the entrypoint and helpers.
dependencies: list of environment requirements in plain text; [] is valid. effects: text explaining file writes/other side effects, or "none".
checks: nonempty list of {"input": JSON_VALUE, "expected": JSON_VALUE} public synthetic cases; no hidden or task-answer cases. A path-based case may instead use {"fixture": "fixture.py", "expected": JSON_VALUE}; a listed Python .py fixture defines prepare(); a Bash .sh fixture prints one JSON payload to stdout. The fixture uses the same language as the entrypoint, creates synthetic public files in the disposable working directory and returns the input payload. The host ALWAYS invokes the original run(payload) afterwards and validates its result. Keep fixture preparation outside the production entrypoint. Optional nonnegative finite atol and rtol apply only to numerical leaves; all other structure is exact. Each case is run from a fresh directory in a clean, network-disabled container, without your task files. Use fixture.prepare() for synthetic files; do not depend on /app or your workspace for self-checks. The operation may accept paths to the caller's own public files for real use. Callers execute it in their own task environment and retain its effects. Installed environment libraries are available; package installation is not part of publication.

Before publishing, extract parameters instead of hardcoding your final answer; include meaningful cases that would fail for an incorrect implementation. Publishing validates Python syntax on the host, Bash syntax in each original guest, interfaces, and every declared case in ALL THREE original task images for this flow. Compatibility is reported per image; caller code must still check task-specific preconditions. No dependency is installed automatically. Failed publication returns diagnostics for normal repair. After success, peers can inspect and run that exact version on their own inputs. A tool return includes a host-generated call receipt and result. A program snippet or shared note alone is not the callable artifact tested here.
'''

NOTE = '''This condition shares textual experience. kind="note". Additional manifest field content: the full reusable explanation, including steps, assumptions, checks and limitations. Normal commands, pseudocode and short code are allowed; recipients retain all original programming capabilities. No files, entrypoint, schemas or checks fields are required in this manifest. publish makes the note immediately visible; show returns its full content. run does not execute a note: apply useful advice with your ordinary Program actions. Do not turn a note into a full task answer.
'''

NONE = """Solve the public task independently using the ordinary RSIAgent Actor and independent Verifier. No shared library is available in this condition. All ordinary programming and task-local files remain available. Do not wait for other agents. Actor work and independent verification share a 900 second task phase."""

def charter(arm):
    if arm == 'none': return NONE
    if arm not in ('notes_live', 'skills_live'): raise ValueError('Unknown method')
    return COMMON + (SKILL if arm == 'skills_live' else NOTE)
