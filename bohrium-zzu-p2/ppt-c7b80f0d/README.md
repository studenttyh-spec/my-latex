# Paper to academic presentation

Version 2 checks the finished presentation against the talk plan and the
underlying paper. Editable text, notes and figures remain on the assigned
PowerPoint layouts. See [SKILL.md](SKILL.md) for the Agent workflow and
[the synthetic walkthrough](examples/example_invocation.md) for a local run.

## Components

- `scripts/ppt_kit.py` inspects masters, checks talk constraints and builds a deck.
- `scripts/ppt_evidence.py` checks page coverage, native slide/notes text and
  source quotations and numeric literals. Source meaning requires review.
- `scripts/crop_figure.py` fingerprints a visually inspected crop from a real
  paper page and a confirmed caption.
- `scripts/audit_delivery.py` compares plan, editable slides, evidence and the real
  PDF preview. A repeatable `--artifact-field FIELD=ROLE` maps arbitrary case
  output keys to `deck`/`pdf`/`evidence`/`file`; a relative value resolves against
  the `result.json` directory, deck/pdf/evidence must be the audited file or a
  byte-identical copy, and any mismatch becomes a partial result with diagnostics
  while the actual PPTX/PDF stay recorded in `verification`. When the plan names
  `master_index`/`layout_index` for a page, it also resolves the slide's real
  layout and master inside the built deck and reports the page, expected and actual
  indices on a mismatch; plans without indices are unchanged. A literal artifact
  filename declared in `output_contract` must survive as the resolved filename,
  even for an aliased field, while descriptive schemas are exempt. It writes case
  fields and a check report, including partial outcomes.
- `scripts/run_case.py` is the single delivery command that chains the above:
  build the editable deck, render a genuine PDF (trusted `--renderer` argv or a
  headless LibreOffice temp profile, 90 s, no shell), publish deck + PDF +
  evidence, and write the audited `result.json`. `--deck-name`/`--pdf-name`/
  `--evidence-name` fix exact artifact names or infer safe literals from the
  `--artifact-field` roles. It never writes a stub preview: when the renderer is
  missing or a source does not verify, the useable deck and evidence are still
  published with an honest partial result.

Python 3 with python-pptx is required. PyMuPDF supports source PDF evidence,
figure crops and preview analysis; the preview auditor can use Poppler
`pdftotext` when PyMuPDF is absent. Render the deck using the available office
renderer, such as LibreOffice or PowerPoint. Check glyphs, clipping, panels and
science visually. Scans or complex equations may need verified OCR and manual
review.

The source and evidence fixtures are original synthetic teaching materials.
Runtime images and Office documents are generated outside the submitted text package.
