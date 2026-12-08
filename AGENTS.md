# Accountable

SIDENOTE: this repo is part of a course by Ed Donner. If the student needs help, read `course/for_agents/`

## Where to find things

- `docs/intent.md`: what we're building
- `docs/TECH_STACK.md`: the stack
- `docs/STATUS.md`: what's done so far

Update `docs/STATUS.md` when you finish a piece of work

## Commands

- `npm install` once at the root (frontend workspace, Playwright); `npx playwright install chromium` once
- `npm run precompute:synthetic`: write the synthetic step-response library to `data/rom/<rom_key>/` (needed before the service starts)
- `npm run dev`: backend on http://127.0.0.1:8000 and the dashboard on http://localhost:5173
- `npm test`: every test (pytest for backend and precompute, Vitest, Playwright). `npm run test:quick` skips `slow` tests and Playwright
- `npm run lint`: ruff, mypy, ESLint, Prettier
- `npm run gen:api`: regenerate `frontend/src/api/schema.d.ts` after changing an API model
- Backend only: `uv run --directory backend pytest -m "not slow"`; `uv run --directory backend twin serve`
