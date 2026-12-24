# Last Free Day

An agent that contests wrong container late fees, and keeps contesting them until the case is closed.

**Status, 24 December 2026:** the rule engine and the synthetic case generator work and are tested. The
agents, the worker, the interface and the evaluation are not built yet. See [docs/PLAN.md](docs/PLAN.md).

This is not legal advice. All companies, containers and invoices are synthetic.

## Run the tests

Needs [uv](https://docs.astral.sh/uv/).

    cd backend
    uv sync
    uv run pytest

Write the sample cases to a folder, with the answer key in `answer_key.json`:

    uv run python -m lfd.generator out --seeds 2

## Credits

Python, Pydantic, ReportLab, pdfplumber, pypdfium2, Pillow, pytest. The full list will follow with the
finished build. AI coding tools (Claude Code) were used to write this project.
