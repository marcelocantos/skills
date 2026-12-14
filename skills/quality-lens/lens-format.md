# Lens format

Each lens is one Markdown file in `lenses/<id>.md` with these sections,
in this order. Keep a lens to one question; a second question is a
second lens.

```markdown
# <Title>

Id: <id>. Version: <n>. Applies to: <product kinds>.

## Question
One sentence an engineer would ask of the system.

## Why it matters
Two or three sentences: what goes wrong when the answer is bad, and
who notices.

## Measurement
The numbers that answer the question, how to capture each one on the
shipped path (commands, probes, instrumentation), what inputs to use,
and how many runs establish the spread. Prefer measurements that need
no sudo and no device.

## Symptoms
What to look for, each with how to find it: code patterns to search
for, runtime observations, and git-history signals.

## Techniques
A table of symptom → technique → trade-off. These are the moves an
experienced engineer reaches for. Cite a real change where one exists.

## Ratchet
The standing check that locks the improvement in: what it runs, what
it asserts, where it is wired, and how its tolerance is set.

## Mechanical or design
Which techniques are mechanical (unattended work is fine once the
ratchet exists) and which are design (proposal and owner decision).

## Not findings
False positives seen before and cases where the "bad" pattern is the
right choice.

## Origin
The change, incident or review that produced this lens.
```

Version the lens when its *Measurement* or *Ratchet* changes, because
older pass records were measured differently.
