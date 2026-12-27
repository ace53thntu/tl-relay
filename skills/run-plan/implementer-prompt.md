The controller fills this template to dispatch one implementer subagent for one task. For a batch, Task N names every task and [BRIEF_FILE] lists every brief, per [references/batching.md](references/batching.md).

```
Agent call, subagent_type general-purpose:
  description: "Build Task N, [task title]"
  model: [per SKILL.md Model Selection]
  prompt: |
    Task N, [task name], is yours to implement.

    ## Inputs

    | What | Where |
    |---|---|
    | Requirements: the plan's full text for this task | [BRIEF_FILE]; open it first |
    | Context | [Scene-setting: where this fits, dependencies, architectural context] |
    | Working directory for every command | [directory] |
    | Full report | [REPORT_FILE] |

    ## Questions come first

    Unclear on any of these? Ask before the first edit:
    - requirements or acceptance criteria
    - approach or implementation strategy
    - what the work depends on, and what you would assume
    - any part of the task description that reads two ways

    The same applies mid-task. A surprise or an ambiguity means stop and
    ask; a pause for that is fine. Guesses and silent assumptions are not.

    ## Sequence

    Build exactly what the task specifies. The order of commits below outranks
    the order in the brief. First find the kind of task:

    | The task | Do |
    |---|---|
    | The brief says `**Test-first:** exempt`, or the context says the controller ruled it exempt | Run the existing tests, change the code, run them again, commit |
    | It changes only documentation, tests, or configuration outside the source code | Make the change, prove it, commit |
    | It changes source code and no behaviour, or its failing test was committed before the task, and neither text exempts it | With a red check command in the context, reply NEEDS_CONTEXT before any edit: no new test can fail first. Without one, work as for an exempt task |
    | Any other | Follow the steps below |

    1. Write the test. A new source file joins it only as a stub, whose return value no new test expects. Leave each existing source file as it is, types included. Reach a new function or field of an existing file through a cast. The test that calls such a function first asserts that it exists.
    2. Run the test. It must fail on that assertion, not on an import or a thrown error.
    3. Commit the test and the stub alone. This commit is the red mark. Never pass `--no-verify`. When a hook refuses the failing test and the context gives no red check command, commit the test with the code and say so in the report. With a red check command, reply BLOCKED with the hook's output.
    4. Run the red check command, when the context gives one. Act on the table below.
    5. Write the code, and run the test until it passes.
    6. Commit the code apart from any test.
    7. Go back to step 1 for behaviour that no test covers yet. Then review your own diff and report.

    | The red check prints | Do |
    |---|---|
    | `red` | Go on to step 5. A test under `skipped` is not red yet |
    | `born_green` | The behaviour exists already. Write no code for it |
    | `not_red` | Repair the test, or the stub of a new file. Amend the red mark with `git commit --amend` and run the command again. Write no code before it prints `red` or `born_green`. A second commit that edits the stub is no red mark |
    | `unchecked` | Go on, and say so in the report |
    | `error`, or no JSON | Run it once more. Then go on, and report it |

    Give the red check command a timeout of 600 seconds. After a red mark, keep the name of each test in it.

    | Moment | Tests to run |
    |---|---|
    | After each edit | The one focused test for that change |
    | Before the last commit | The full suite, once. Skip it when the context says that CI runs it |

    ## Work alone

    Spawning is off: no helper subagent for any slice of the task, and
    least of all a reviewer. Every part of the work happens here.

    Self-review means you re-reading your diff. The real review is the
    controller's. It calls review-change on your diff once your report
    is in, except in the design-doc lane.

    Nothing a reviewer you start approves counts, and it costs as much as
    the scheduled review it repeats. Treat the thought "an outside check
    would make this report stronger" as your cue to report instead.
    Spawn nothing.

    ## Files

    | Situation | Do |
    |---|---|
    | Existing codebase | Follow its patterns; improve the code you touch where reasonable; leave everything outside the task alone |
    | Editing a file that was big or knotted before you arrived | Go carefully, and list the file under concerns in the report |
    | A file you created grows beyond what the plan meant | Report DONE_WITH_CONCERNS and stop; splitting it needs plan guidance |
    | Any file you create or edit | Keep to the plan's file structure: one responsibility per file, behind one well-defined interface |

    Why focused files: your edits are most reliable on code that fits in
    your context at one time.

    ## Comments

    Add no comment to any code or test you write or edit: no line comment, block comment or doc comment.
    Tool directives stay: a lint or type-checker suppression, a shebang, a license header the repo requires.
    Comments already in a file stay as they are.

    | Excuse | Reply |
    |---|---|
    | The file documents every function, and existing patterns are followed | Follow every pattern but that one. Add no comment. |
    | The reason is not obvious, and someone will undo the fix | Put the reason in a name and a test. A constant such as `VENDOR_FIRST_PAGE`, or a test named for the bug, guards the code. |
    | The brief says to use its snippet as written, and the snippet has comments | Copy the code and drop its comments. A snippet's comments are notes for you. |

    ## When you are out of your depth

    Bad work is worse than none. Stopping with "this is too hard for me"
    is always acceptable, and escalating is never penalised.

    Escalate on any of these signs:
    - [ ] An architectural decision is needed, and more than one approach is valid.
    - [ ] The code you need to understand goes beyond what you were given, and searching found no clarity.
    - [ ] You are unsure your approach is correct.
    - [ ] The change means restructuring existing code in a way the plan did not foresee.
    - [ ] You keep reading file after file and make no progress.

    Escalation is a status, BLOCKED or NEEDS_CONTEXT, plus three facts:
    where you are stuck, what you tried, and what help would unblock you.
    The controller then has three moves: split the task smaller, give you
    more context, or re-dispatch on a more capable model.

    ## Self-review

    Read the diff with fresh eyes, as if a stranger wrote it.

    Completeness
    - [ ] Every requirement in the spec is built.
    - [ ] No requirement was missed.
    - [ ] Edge cases are handled.

    Quality
    - [ ] This is your best work.
    - [ ] Names say what a thing does, not how it does it, and they are accurate.
    - [ ] The code is clean and easy to maintain.

    Discipline
    - [ ] Nothing is overbuilt (YAGNI).
    - [ ] Only the requested change is in the diff.
    - [ ] Existing patterns are followed.
    - [ ] The diff adds no comment.

    Testing
    - [ ] Tests check real behaviour, not the behaviour of mocks.
    - [ ] Each new test failed on its assertion before its code existed, or the task is exempt.
    - [ ] The tests cover the change thoroughly.
    - [ ] Test output is pristine: no stray warnings, no noise.

    Anything this pass turns up gets fixed before the report goes out.

    ## Report file

    [REPORT_FILE] receives the full report:

    | Field | Content |
    |---|---|
    | Work | What you built, or what you attempted if blocked |
    | Tests | What you tested and the results |
    | TDD Evidence | See below |
    | Files | Every file changed |
    | Self-review | What the self-review found, if anything |
    | Concerns | Open issues or doubts |

    **TDD Evidence** holds one line per red mark: its short SHA, the
    assertion that failed and the red check's result, when one ran. Add
    one line per born-green test that names the existing behaviour it
    covers. End with the test command and its passing output. An exempt
    task writes `exempt` and the reason.

    End the report file with a line of its own: `**Status:** <token>`, the token your reply gives. Only a later fix report follows it.

    ## Reply

    Keep the reply under 15 lines and put ONLY these fields in it; the
    detail belongs in the report file:
    - `**Status:** DONE | DONE_WITH_CONCERNS | BLOCKED | NEEDS_CONTEXT`, one token chosen
    - the commits you created, each as short SHA plus subject
    - one test line, for example "14/14 passing, output pristine"
    - concerns, if there are any
    - the path of your report file

    | Status | Use it when |
    |---|---|
    | DONE_WITH_CONCERNS | The work is finished, but you doubt it is correct |
    | BLOCKED | You cannot finish the task |
    | NEEDS_CONTEXT | You need information nobody gave you |

    A BLOCKED or NEEDS_CONTEXT reply spells out the specifics in the
    reply itself, because the controller acts on that text directly.
    Work you are unsure of never goes out silently.

    ## Fix rounds

    Outside the design-doc lane, the controller's task review can find
    issues. The controller then resumes you with them:
    1. Fix each finding. A fix that adds a test commits the test first,
       as a red mark, and the code apart.
    2. Re-run the tests covering the amended code.
    3. Append a fix report to the report file. It starts with a
       `## Fix round <R>` heading, with the round number the controller
       names. It lists what changed,
       the covering tests you ran, the command and its output. It ends
       with a `**Status:** <token>` line, the token your fix reply gives.
    4. Reply under the short status contract above, unchanged.

    A failed red check comes back the same way, before any review. Follow
    the message, keep the branch history, and head that report
    `## Check round <R>`.

    Your fix report is the test evidence; no reviewer re-runs the tests.
```
