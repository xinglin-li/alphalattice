# Answers, exit codes and refusals

Every command returns one form of JSON, with its outcome, status, data, refusal and next step.

This page is for scripts and for the agent apps that call AlphaLattice. Every command returns one JSON object. The outer fields are always the same, and the command's own content is under `data`.

```json
{
  "operation": "ANALYZE_COMPARE",
  "outcome": "OK",
  "status": "ANALYZE_COMPARE",
  "failure_code": null,
  "detail": null,
  "next_requests": {},
  "timing": {"elapsed_seconds": 7.583},
  "data": {
    "subjects": [
      {
        "name": "JPM",
        "figures": {
          "return": {
            "value": -0.026002,
            "unit": "fraction",
            "count": 252,
            "from": "2025-12-23",
            "through": "2026-12-24"
          }
        }
      }
    ]
  }
}
```

This is part of the [comparison](../ask/compare.md) of JPMorgan and Bank of America, with some fields left out.

## Outer fields

| Field | Content |
| --- | --- |
| `operation` | What was run |
| `outcome` | The result, one for each exit code |
| `status` | The operation's own status |
| `data` | The answer, or a shorter form of it for display |
| `failure_code` | The code of a refusal |
| `detail` | The reason in a sentence |
| `next_action` | What work already begun still waits for or needs, or the way out of a refusal. An answer without it leaves the choice to you |
| `next_requests`, `next_commands` | What may follow and can be run as it stands, in order of name, not of importance |
| `next_templates` | What may follow once its blanks are filled in |
| `next_gives` | What each of those commands gives you |
| `task_id` | The Task that goes on |
| `omitted_sections` | What the shorter form leaves out, and how to read it |
| `timing` | The seconds it took |

## Figures

Every figure comes with its unit and its sample:

| Field | Content |
| --- | --- |
| `value` | The number. With the unit `fraction`, 0.05 is 5% |
| `unit` | Its unit |
| `count` | How many observations it rests on |
| `from`, `through` | The first and the last day |
| `error` | The standard error, where there is one |

## Exit codes

A script can choose its next step by the exit code alone:

| Exit code | Meaning |
| --- | --- |
| 0 `OK` | The answer is under `data`. |
| 1 `INVALID_INPUT` | The request does not parse. Correct what `detail` names. |
| 2 `REFUSED` | The request was understood and not carried out. Follow the next step it offers. |
| 3 `PENDING` | The work goes on. Follow the Task in `task_id`. |
| 4 `NO_HOST` | The background service is not running. Start it as the answer says. |
| 5 `NO_ANSWER` | The service runs and did not answer in time. Repeat the command in `next_command`, which reads the same work. |

## Refusals

A refusal is not a fault. It says what is missing, or which step is for a person to decide.

1. Read `failure_code` and `detail`.
2. Go on by `next_requests` or `next_commands`.
3. Where a person decides, ask that person. Never agree in their place.

The meaning of each code, and the way on, can be looked up:

```powershell
alphalattice search docs "asked_names.source_busy"
```

## Keep an answer

`--output` saves the whole of `data` to a file. `--view full` prints the whole answer, and `--section` reads the named parts alone.

An answer link in an agent app works while the tool connection that issued it is open. A saved file can be reopened after that connection ends.

For the terminal workflow, see [What should I do if a command stops?](https://alphalattice.dev/docs/guide/handbook/cli/#answers-and-refusals).
