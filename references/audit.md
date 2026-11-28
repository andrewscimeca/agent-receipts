# Auditing a system for sources

Use this when asked to check an existing dashboard, agent, report, pipeline or portal against the framework. The output is a scorecard file plus a short answer in chat. The audit reads only. It changes nothing until the fixes are agreed.

## 1. List every value

Walk each surface and write one row per value (or per field, when a table repeats it):

- every page and panel a person sees
- every message, email, text, quote or file the system sends
- every price, total and figure that feeds a decision
- every value a model or agent writes into an answer
- every lookup table and data file the code reads (each is a value source in itself)

Start with money, prices, and anything that reaches a customer, a bank or an outside party. Those rows are audited first and fixed first.

## 2. Score each value on five questions

| # | Question | Pass when |
|---|---|---|
| S | Is there a source record? | The fields in SKILL.md 2.2 exist where the value is stored, not just a free-text note. A source field that only has to be "at least N characters" is a fail: it must point at a stored record or file. |
| R | Is the source rank 1? | It is the original record. Rank 2 passes if the script is kept and named. Rank 3 passes only for "what a person said". |
| P | Is there a picture? | A picture of the spot exists, taken at read time, and the page can show it. Saved raw bytes with a fingerprint count as half (a fix is to add the picture). |
| I | Did it pass an input check? | At least one of I-1 to I-8 runs in code before use, and the check is proven to catch a planted wrong value. |
| O | Did its result pass an output check? | At least one of O-2 or O-3 runs against something independent, and its result reaches the page or the verdict that a person reads. A check whose result is stored but never shown or never stops anything is a fail. |

Also check, once per system:

- **Fresh:** data files carry the builder's version and the fingerprints of what they were built from, and a builder changed after its output was made is caught. (A builder edited today with yesterday's output still live is STALE.)
- **One copy:** the code that actually runs is the code the proofs cover. Name the path that runs and the path that was tested.
- **Not found:** an empty result says what was tried; a failed read never overwrites an earlier good value with nothing.
- **Kept:** pages read from the web are saved with a fingerprint, not read in a temp folder and thrown away.
- **Sent text:** every number in an outgoing message is tied to the source of that number, not only to "some tool printed this number".

## 3. Prove each finding before it goes in the report

A finding is a claim. Each one names the file and line, and the most serious ones are confirmed by reading the code or running a script, not by repeating a helper's report. Say how many were confirmed that way.

## 4. Write the scorecard

One file per audit, beside the system or in a dated folder. Shape:

```
# Source audit: <system>, <date>

Counts: <n> values listed. S <a>/<n>, R <b>/<n>, P <c>/<n>, I <d>/<n>, O <e>/<n>.

## Fix first (money, prices, sends)
1. <value> | <file:line> | fails <letters> | what is wrong in one line | the fix in one line

## Then
...

## What already works (keep it)
- <pattern> | <file:line>
```

No caveat paragraphs. A row the audit could not settle says what would settle it.

## 5. In chat

The answer first (how many values pass all five), the three worst gaps in one line each, and the path to the scorecard. Then the one decision that waits on the owner, if any.
