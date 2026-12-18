# Legi-Assist PA

Explore Pennsylvania bills and resolutions, check their current prints, inspect changes and follow fiscal notes back to the official documents. Legi-Assist PA is an independent open-source project with no government affiliation.

## Local workspace

The local distribution includes a blank .env.local, sample archives and cached public documents.
Open **data/2025_0/index.html** directly in a browser. Refresh the offline viewer with

```bash
python run_pipeline.py --archive data/samples/2025_0.zip --briefs --notes
```

To test the two models, edit GEMINI_API_KEY in .env.local, then run the following from this directory.
It uses the cached PA print and contacts Google for analysis. It may incur charges.

```bash
python run_pipeline.py --archive data/samples/2025_0.zip --bill SB1014 --notes --ai --workers 1
```

The viewer is rebuilt on each run. Leave off --ai to return to offline screening.
Keep the private file and the generated data directory out of source control.

## Agency and PDE review

[Read the scoring rules and evidence guide](IMPACT.md). The explorer scores eight Pennsylvania departments and distinguishes explicit PIMS references, proposed deletions, reporting, school entities, timing and funding. The detailed review queue includes 13 print-specific issues. All screening works without an LLM.

## Get started

Use Python 3.11+ and a modern browser with DecompressionStream. The index and native OpenDocument reader use the standard library.

```bash
python run_pipeline.py --session 2025_0
```

Open **data/2025_0/index.html**. The source template lives in web/template.html. Each generated page is self-contained and works offline. Search by bill number, memo subject, official title, prime sponsor, act or committee. Save measures in the browser, filter the list and export the results as CSV. Local file storage may be temporary in some browsers. Official links require internet access.

For an education example, use All legislation and search for SB 1014. Open Bill text to compare struck passages with additions. The Notes tab distinguishes fiscal estimates for other versions.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python run_pipeline.py --session 2025_0 --bill SB1014 HB17 HB2527 HB1330 HB1189 SB377 SB997 --notes
```

On Windows activate with `.venv\Scripts\Activate.ps1`. PyMuPDF is optional for PDF fallback and note extraction. See [its license](https://pymupdf.readthedocs.io/en/latest/about.html#license-and-copyright) before deploying or distributing a PDF-enabled build.

## Sync options

| Option | Effect |
| --- | --- |
| `--session 2025_0` | Odd start year and regular session. Use `2023_1` for the first special session of 2023–24. |
| `--archive path/to/file.zip` | Read a downloaded ZIP or raw XML. Omit document options for a fully offline build. |
| `--bill HB17 SB1014` | Fetch these prints while retaining the session-wide index. |
| `--limit 10` | Fetch the ten most recently updated measures. |
| `--all --workers 4` | Fetch the entire session. Start small. A first pass generates thousands of requests. |
| `--notes` | Extract selected fiscal and actuarial PDFs. Links are always indexed. |
| `--refresh` | Ignore document and analysis caches for selected records. |
| `--out path` | Set the output parent directory. Use separate paths for simultaneous builds. |

Each run reads one [General Assembly session index](https://www.palegis.us/data). The importer checks the count and identity of records, parses EST and EDT timestamps into UTC and retains the chamber, type, subtype, sponsor order, committee actions, recorded vote strings and act designations. Historical coverage varies. The older data can lack update times and document URLs. The importer builds a text URL when a printer number is available.

Within each session directory, **legislation.json** contains complete records, including extracted content when available. **frontend_data.json** contains the compact search index. **errors.json** lists failures for retry. Partial runs return a nonzero exit status. Cache keys include the source URL and update time. Use a refresh to detect corrections to an unchanged URL without a new timestamp. Cache files and generated pages stay outside Git.

```python
import json
from pathlib import Path

records = json.loads(Path("data/2025_0/legislation.json").read_bytes())
education = [r for r in records if "Education" in r["topics"]]
for r in education[:5]:
    print(r["BillNumber"], r["pn"], r["act"], r["url"])
```

## Version and evidence rules

- Use body and type for links, including joint resolutions and appropriation bills. Special sessions include the session number in the URL.
- Select the highest printer number unless the newest history entry (sequence 01) and the last numbered action agree on a restored lower number. The 2025–26 archive includes [HB 1189](https://www.palegis.us/legislation/bills/2025/hb1189), [SB 377](https://www.palegis.us/legislation/bills/2025/sb377) and [SB 997](https://www.palegis.us/legislation/bills/2025/sb997). One print supplies the text. No amendment merging is needed.
- Select the latest numerical fiscal and actuarial groups independently. For a restoration, prefer a group matching the restored version. Label mismatches and exclude other prints from AI fiscal analysis. No note means the cost is unknown.
- DOC links can return ODT archives. Resolve named and automatic styles, preserve brackets, mark strikeouts with `~~` and insertions with `<ins>`, and respect capitalization. Text extraction flattens tables and omits drawings. PDF conversion estimates strikeouts from vector lines and rectangles. It may include margin numbers, misread tables or omit underline information.
- The act field requires a matching action and supports letter suffixes. Refer to the official record and final act for legal use. A sponsor's subject can differ from later amendments. It is labeled separately, and the full memo is linked. Topic tags use transparent metadata keywords in pipeline/qa.py. They are screening aids and do not establish agency impact.

## Optional Gemini analysis

No key is needed to build or browse a snapshot. To try one public bill, copy
`.env.example` to `.env.local` in the project root, set GEMINI_API_KEY in that private
file and run the command below. Shell variables take priority over `.env.local`, then `.env`. The parser accepts one NAME=value per line.
Never put a key in HTML, a command argument, a commit or an issue.

```bash
python run_pipeline.py --bill SB1014 --notes --estimate
python run_pipeline.py --bill SB1014 --notes --ai --workers 1
```

Open the generated HTML, choose All legislation and find SB 1014. Select **AI analysis**.
Under Filters, Topic includes separate AI topic and AI reporting options. Record
filter can restrict the list to analyzed bills or uncertain topic/reporting classifications. CSV exports
include both decisions, confidence values, review flags and agency ratings.
The detailed analysis is also available in legislation.json.

- **AI_MODEL** defaults to `gemini-3.8-flash`. It summarizes obligations, responsible parties, stakeholders, implementation dates, education reporting, fiscal effects and relevance to eight PA departments. Ratings range from 1 for incidental relevance to 5 for direct implementation. Each rating requires a matching excerpt. Missing matching fiscal notes leave funding unknown, and state `$0` notes with local or indeterminate costs remain null for `funding`. A single dollar estimate can obscure time periods or offsetting impacts. Read the note. Set `THINKING_LEVEL` (or `--thinking-level low|medium|high`) to control Flash reasoning effort.
- **DECISION_MODEL** defaults to `gemini-decision-1`. One [Decisions API](https://aistudio.google.com/docs/decisions-api) request independently classifies the native bill text by main topic and PDE reporting impact (including additions, revisions and bracketed repeals) and retains runner-up probabilities. Neither classification changes the rule-based scores. Confidence below 75%, Other or insufficient evidence triggers review. This threshold is a starting point and has not been validated on PA bills.
- **Cost control and offline reuse**: Use `--estimate` to preview uncached call counts, estimated tokens and USD cost before making live requests (works offline with cached documents). Use `--decisions-only` to run or estimate only the lower-cost Decisions API triage step, `--short-quotes` to request stricter 4–8 word verbatim excerpts on retries, and `--cached-ai` to rebuild the viewer from validated cached Gemini entries offline without an API key.
- The `--ai` flag sends selected public documents to Google and may incur charges. Start small. Each uncached bill can trigger two requests, with bounded backoff on transient HTTP 429/5xx responses. Cache entries depend on the model, thinking level and request content. A failed decision can be retried without repeating a successful summary. Avoid --refresh unless you intend to repeat calls. Oversized inputs and unavailable models may fail. Check errors.json and rerun the same command after resolving errors. Only validated pairs appear in the viewer. Generated statements require human verification.

### PDE analysis with Gemini 4 Neon

Use `--neon` to analyze PDE candidates with [Gemini 4 Neon](https://aistudio.google.com/docs/models/gemini-4-neon) through the Interactions API. It uses low thinking, a 65,536-token output limit and Google Search. The prompt restricts statutory analysis to the supplied print and fiscal analysis to matching notes. If the response reports search activity, tool use or citations, the pipeline discards it and records the omission in `errors.json`. Review errors before retrying to avoid duplicate charges.

The commands below use a separate output directory. The first downloads public documents and notes. The second estimates costs without sending evidence to Google. A minimum score of 1 includes even committee and memo matches. Omit `--min-score 1` for the usual title-level threshold of 35.

```bash
python run_pipeline.py --session 2025_0 --agency PDE --min-score 1 --notes --out data/neon
python run_pipeline.py --session 2025_0 --agency PDE --min-score 1 --neon --estimate --out data/neon
```

Use the same `--archive` on both runs to pin the session when a local ZIP is available. After reviewing the estimate, replace `--estimate` with `--ai --notes` for a paid run or `--cached-ai` to reuse validated responses. Neon has its own summary cache and shares the independent Decision cache within the same output directory. The estimate assumes 1,000 to 3,000 output tokens including thinking per print. Actual usage can exceed this range. Check Google billing for search charges. The session folder also includes **pde_neon.csv** with the selected measures, analysis status, excerpts, matching fiscal note links and separate Decision classifications.

To inspect only newly added or updated prints without making model calls, run `--delta`. Fetch any changed prints and notes first (without `--best-cached` or `--cached-ai`), then rebuild the viewer strictly offline using the best validated cached summary per bill (`gemini-4-neon` → `antigravity-agent` → `gemini-3.8-flash`) with zero model or document downloads:

```bash
python run_pipeline.py --session 2025_0 --agency PDE --min-score 1 --delta
python run_pipeline.py --session 2025_0 --agency PDE --min-score 1 --notes
python run_pipeline.py --session 2025_0 --agency PDE --min-score 1 --best-cached
```

### GitHub Actions

On your fork, enable Actions if needed. In Settings → Secrets and variables → Actions,
add GEMINI_API_KEY as a repository **secret**. Optional repository variables AI_MODEL
and DECISION_MODEL override the defaults. Under Actions → Pennsylvania legislation →
Run workflow, choose main, session 2025_0 and check the billable Gemini option
to analyze the ten curated measures. Download the pa-legislation artifact.
Only the manually selected analysis step receives the key. Scheduled runs, pushes
and pull requests use no model credentials. Each hosted runner starts with a fresh
cache. Use the local command above for single-bill tests and persistent caching.

### Other providers


Install Pydantic 2 plus the SDK of your chosen provider. Example for an already installed local Ollama model:

```bash
python -m pip install 'pydantic>=2,<3' ollama
python run_pipeline.py --bill HB17 --notes --model-family ollama --model llama3.2
```

Other choices are gpt (openai, OPENAI_API_KEY), legacy single-model gemini (google-genai, GEMINI_API_KEY), anthropic (anthropic, ANTHROPIC_API_KEY) and anthropic_bedrock (anthropic[bedrock], AWS credential chain). Export variables in the shell. Provider calls are opt-in and may cost money. A hosted provider receives selected public bill text and matching fiscal excerpts or notes. Do not use private data. No keys are embedded in the viewer.

Analysis is restricted to native prints. It removes struck passages and excludes sponsor memos. It checks that one quoted excerpt appears in the supplied bill and labels missing fiscal evidence. That check cannot verify all generated claims. Review every draft and ensure the model context fits the entire document. Analysis appears for bills selected on an analysis run. Rerun the same command to reuse matching cached answers.

## Interface

The one-file viewer uses [USWDS 3.14.0](https://designsystem.digital.gov/how-to-use-uswds/) form controls, buttons, skip links, focus indicators, Public Sans and Merriweather. It identifies the project as independent. Its custom layout shows results and detail side by side on larger screens. On phones, open a result and choose Results to return. Press Enter in search to open the first result. Saved measures are session-specific. About explains the coverage and scoring.

Edit web/template.html, web/app.js and web/app.css, then rerun the Python command. The build embeds these files, the data and a small selection of USWDS styles and fonts in a single document. No CDN or frontend build server is required. The generated file needs a recent browser with DecompressionStream support.

The software retains the original MIT license. The selected component rules and unmodified WOFF2 files in web/vendor/uswds.css came from the [official v3.14.0 distribution](https://github.com/uswds/uswds/releases/download/v3.14.0/uswds-uswds-3.14.0.tgz). Font licensing and design system notices appear in [OFL.txt](web/vendor/OFL.txt) and [USWDS-LICENSE.md](web/vendor/USWDS-LICENSE.md). These notices are also embedded in About. No federal affiliation or accessibility certification is claimed.

## Maintenance

```bash
python -m unittest discover -s tests -v
node tests/explorer.mjs data/2025_0/index.html
```

The second command requires Node 22+ and tests explorer logic against a generated file. CI runs Python tests on pushes and pull requests. Once enabled on the default branch, scheduled and default manual runs build HTML and review CSV artifacts with the 2025_0 brief set when available, without model credentials. Set the session in .github/workflows/pa.yml at rollover. The workflow has read-only repository access and makes no commits or deployments.

## Credits and licensing

The Maryland State Innovation Team’s [Legi-Assist](https://github.com/Maryland-State-Innovation-Team/Legi-Assist/tree/37321b9d81fa8c42c73691f3ca70813cfb266af1) inspired this project. We reused parts of its open-source code for model integration, PDF conversion and parallel processing under the [MIT license](LICENSE).

Pennsylvania legislative materials are separate from the software license. See the [General Assembly’s legal notices](https://www.palegis.us/legal).
