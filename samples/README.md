# Sample proposals

Made-up PDFs only. The made-up test set is in `proposals/`, with the answers in `expected/`. See `proposals/READ_ME.txt`. Files about real events are never saved in Git, and PDFs anywhere else are blocked.

**Never use a real proposal**, also not Chip Mong, SSEAYP or YFE, unless the owner gave permission.

Include: complete, missing details, no amount, no money needed, packages, a package without a price, another ride app as a sponsor, too expensive, a small event (no warning), a city outside Cambodia, an event type that is not on our list, no parking or ages, a brand risk such as beer with students, a 12-month deal, a scanned PDF, a damaged PDF, a PDF that gives orders to the AI, and files that are not proposals.

**One sample must score 75: Night Run.** Mostly working professionals, ages 15 to 45 and over, limited parking, reach 9,000, rides 900, and booth, stage, logo and pickup point.

Put the correct answers in `expected/` as JSON with the same file name, in the `ProposalRead` shape.

## Is Jev right?
1. Two people read each PDF and choose approve, counter offer, ask for info or decline. **They do this before they see Jev's answer.**
2. If they disagree, they talk and choose one.
3. Write it in `expected/decisions.csv`: `file,person_1,person_2,agreed`.
4. Compare with Jev. Target: 8 of 10 the same.

## Compare saved PDF reads (AI1 1.3)

Save each raw ProposalRead in `samples/runs/<run>/<PDF stem>.json`. For a confirmed
document read failure, save an empty `<PDF stem>.failed` instead. Never mark a
network or quota error as a damaged document. Leave untested files absent.

From the repository root run `python3 samples/check.py <run>` for all labels or
add `--first` for the priority set. Supply multiple run names oldest first to
use the latest available response per PDF. Use one consistent run for final results.
The script makes no API calls. It prints differences and writes `comparison.csv`
(or `comparison-first.csv`) inside the last run folder.

Each scalar, score fact, package count and package field counts once. Age and
visibility lists ignore order. Text ignores case and repeated whitespace.
Allowed alternative types count as matches. Review differing nonempty names,
venues and support notes for the same meaning across languages. The automatic
percentage includes review items in the denominator only. Missing runs are
reported separately. Rejections use only the two classification flags and damaged
files use a single failure check. Check the 90% target after reviewing the CSV.

Run offline tests with `python3 -m unittest discover -s samples -p test_check.py`.

The accompanying `fields.csv` (or `fields-first.csv`) groups repeated package fields
across tiers. To review wording, copy the comparison CSV to `reviews.csv` in the same
run folder. For each review row, change only its status to `accepted` or `rejected`,
then rerun the command. An accepted decision counts only if the file, field and both
values still match. Keep the original responses and expected answers unchanged.

The terminal also shows accuracy by language. Exit code 0 means the selected set
is complete and reached 90%, 1 means it fell short, and 2 means incomplete,
invalid or pending review. These are field matches, not the percentage of
entirely correct PDFs.

## AI1 2.1 question matching benchmark

On 28 December 2026, Qwen 4 35B via Vercel AI Gateway matched all 53
[questions](questions.json) in one live run at commit `e1f3f62`.
The first 30 standard questions in file order scored **30/30**, exceeding
the [AI1 target](../docs/roles/AI1.md) of 27/30.

| Question set | Correct | Accuracy |
| --- | ---: | ---: |
| Standard (includes the first 30) | 40/40 | 100% |
| Trick | 13/13 | 100% |

All 53 requests returned valid responses. Mean response time was 1.272 s,
median 1.156 s, 95th percentile 2.470 s and maximum 3.858 s, excluding
pauses between requests. Total usage was 54,004 tokens.

To repeat the accuracy check with the test gateway configured, run
`.venv/bin/python ../samples/check_questions.py` from `backend/`.
This makes live calls. The [checker](check_questions.py) accepts any listed
label and requires matching saved answer IDs for `answered` and `partly`.
Check logs for failures because a fallback to `unknown` can match an expected
label. Timing and usage were recorded separately for this run.

This measures the matcher on fixed examples. It does not cover Telegram
delivery or predict accuracy on new questions.
