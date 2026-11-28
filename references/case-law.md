# Case law

The ways numbers go wrong that this framework is built to stop. One line each: the failure, how it gets caught, the rule that prevents it. When a new failure happens in your own work, add a line in the same shape, in general words, with no names or real figures.

| # | The failure | How it gets caught | Rule |
|---|---|---|---|
| 1 | A count from a record about something else (a benefits filing, a mailing list) is shown as the real count, and is off several times over. | Asking "which record says that?" and finding a record that counts the real thing. | 2.1: a proxy is not the record. Show what a record states, or say it is not public. |
| 2 | A modeled estimate is shown as another company's real figure. | Asking for the document behind it. | 2.1: a model is never shown as their number. Our own models are labeled as ours. |
| 3 | Findings lean on what people wrote in email; an independent check against the records overturns many of them. | A checker that reads the records, not the email. | 2.1 and O-3: email points to the record; the record is the source. |
| 4 | "No past case does X" turns out false; the survey behind it had silently dropped records. | Rerunning the claim over every record, with the count. | I-4: any "none" or "all" claim is computed over every record and says how many. |
| 5 | Messages are reported as failed; the provider's own record shows most were delivered, some late. | Reading each one back from the provider. | O-5: prove a failure before saying it. |
| 6 | Pictures of a program's output are redrawn by our own code, and some are wrong. | Comparing against the program's own output. | 2.3 and O-4: the picture is the program's own output; fix inputs, never outputs. |
| 7 | A figure has a source link but no picture of the file and cell, so nobody trusts it. | The reader asking to see the file. | 2.3: every figure's Source shows the file as it looked, with the spot outlined. |
| 8 | A report arrives with a page missing; its printed total no longer matches its rows. A check notices but does not stop it, and the short count is used. | The reader asking why the count is low. | I-2: a record that disagrees with itself is held, not used. |
| 9 | A known, accepted exception raises the same warning on every run until people stop reading warnings. | Someone asking why it keeps warning. | 2.2 ruling: store the person's decision word for word with name and date, show it beside the value; delete it and the warning returns. |
| 10 | A check compares against a typed constant that went out of date; a correct system shows red for weeks. | Reading the check against the live records. | O-6 and I-8: checks read live counts, not typed constants. |
| 11 | A rule is read from a document about a different item than the one it is applied to. | Asking why one result is wrong. | I-1: the record must be about the thing it is used for. Quote the deciding words. |
| 12 | Values typed into past work carry no record of where they came from, and the same input has different values on different jobs. | Counting every saved job by script. | 2.2: every typed value records its source. I-5: two values for one input means ask. |
| 13 | A "source" field passes if it holds a few words; it points at no stored document. | Auditing the source fields. | Audit S: a source points at a stored record, not free text. |
| 14 | A page found by a lookup is read in a temporary folder and thrown away: no copy, no fingerprint, no picture. | Auditing the reader. | 2.3: web sources are saved with a fingerprint and a picture at read time. |
| 15 | A check against an outside service finds bad values, but nothing that makes the final result reads the check. | Auditing what each check feeds. | O-9: a check whose result never reaches the verdict is not a check. |
| 16 | A "ready" verdict looks at one check while another check (a replay against past real cases) shows large differences. | Recomputing the replay by script. | O-9: the verdict a person reads includes every output check. |
| 17 | A table builder is changed; the table it makes is still the old one, with no builder version inside it. | Comparing file times. | I-8: data files carry the builder version and input fingerprints; a newer builder marks them stale. |
| 18 | Regular loads skip the independent check that was used to prove the method on a test set. | Auditing the load path. | O-8: the check that proved the method runs on every load. |
| 19 | A cell picture comes from a newer version of the file than the figure beside it. | Auditing how pictures are stored. | 2.3: picture and value come from the same read, same fingerprint. |
| 20 | Headline figures name their source only in hover text, with nothing to open. | Clicking every figure. | P-1: every figure opens its Source. Hover text is not a source. |
| 21 | When two sources agree, the comparison is not shown at all, so "checked and agreed" looks the same as "never checked". | Asking whether a figure was checked. | P-2: show agreement and its time, not only mismatches. |
| 22 | A failed check quietly removes links or rows from the page. | Noticing something missing. | P-2: a failed check shows what failed; it never removes things silently. |
| 23 | The database lets values in with no evidence; names are made up from web addresses. | Reading the schema. | 2.2: the store itself requires the source fields. |
| 24 | An agent's chat text is not always kept word for word in its saved history, so a status said only in chat can be lost. | A monitor that could not find the status the agent had said. | Section 0: the status goes to a file (status.py); chat text is a fallback. |
