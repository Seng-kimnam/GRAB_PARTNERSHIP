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
