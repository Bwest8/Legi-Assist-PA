# Legi-Assist PA

Independent Pennsylvania adaptation of https://github.com/Maryland-State-Innovation-Team/Legi-Assist. Preserve MIT attribution, vendor notices and official links. The intended fork is Bwest8/Legi-Assist-PA. Check Git state before work. Keep work local until explicitly authorized to commit, push or publish.

## Architecture and evidence

- Use Python 3.11+, minimal dependencies, deterministic processing and incremental caches. Read README.md and IMPACT.md for coverage, scoring and limitations.
- run_pipeline.py coordinates session ingestion, document selection, analysis and exports. Use palegis.us bulk session XML. Respect restored printer numbers. Prefer native /DOC/ ODT over /HTM/. PyMuPDF supports PDF fallback and notes.
- Preserve underline additions, bracketed statutory deletions and struck amendments separately. Exclude struck language from model input. Keep sponsor memoranda separate from statutory evidence. Use only matching fiscal notes for fiscal analysis. Missing evidence means unknown cost.
- Keep official facts, deterministic screening, print-specific reviews and AI interpretations distinct. Preserve session, measure, print, source links and evidence references. Maintain statewide agency support in pipeline/impact.py. PDE and PIMS reviews in pipeline/reviews.py are specific cases.
- Edit web/ sources for the standalone responsive USWDS explorer. Preserve offline access, keyboard navigation and accessible controls. Generated data/ files are ignored, including local sample archives. Do not assume samples exist on a fresh checkout.

## Model boundaries

- User manages .env.local. Never print, commit, log or embed credentials in client code or artifacts. Use public legislative evidence only. Verify API contracts and prices against current Google documentation.
- Gemini Flash produces structured summaries, fiscal, stakeholder, timing, agency and education analysis with evidence. Gemini Decision uses the dedicated Decisions API for policy and reporting classification, confidence and review routing. Keep independent model caches. Invalidate affected entries for changes to inputs, models or prompts.
- Model calls are opt-in. Estimate costs first. Never run full-session paid AI without explicit approval. Avoid --refresh when testing cache reuse.

## Local checks

Create .venv with python -m venv .venv, activate it and run python -m pip install -r requirements.txt. Add regression tests for significant changes. Run from the repository root.

    python -m unittest discover -s tests -v
    python run_pipeline.py --archive data/samples/2025_0.zip --briefs --notes
    node tests/explorer.mjs data/2025_0/index.html

The second command relies on cached documents for offline use. Check errors.json and coverage. Node checks require Node 22+. For authorized single-bill live validation with credentials use

    python run_pipeline.py --archive data/samples/2025_0.zip --bill SB1014 --notes --ai --workers 1

Each run rebuilds the viewer. Preserve cached model responses and distinguish cached results from live verification.
