# Contributing

1. Install as described in the README.
2. Before a pull request, run `ruff check backend scripts`, `pytest` in `backend/`, and `npm run build` in `frontend/`.
3. A change to a protection needs a test that fails without it.
4. A change to behaviour needs a new benchmark run. Commit the results, even when they get worse.
5. Prompt changes invalidate recordings. Run the live track and `scripts/record_demo.py` again.

New tool: declare it in `registry.py` with its schemas, permission, severity and timeout. If it changes state, add its
evidence requirements and support conditions in `evidence.py`.
