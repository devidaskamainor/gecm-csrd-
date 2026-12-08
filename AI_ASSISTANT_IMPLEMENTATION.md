# GECM Smart Assistant — Implementation Summary (Google Gemini Free Tier)

The **GECM Smart Assistant** has been integrated as an additive feature into the existing **Centralized Students Records & Document Issuance Portal** (Government Engineering College, Mosalehosahalli) using **Google's Gemini API free tier** via the official `google-genai` Python SDK (`google-genai>=1.0.0`), without modifying existing database schemas, authentication, dashboards, or approval workflows.

## 1. Configuration (`config.py`, `.env.example`)

- `AI_PROVIDER=google`
- `GEMINI_MODEL=gemini-3.1-flash-lite`
- `GEMINI_API_KEY` (stored exclusively on the backend in `.env`; never exposed to the browser or committed to `.env.example`)
- `AI_TIMEOUT_SECONDS=20`
- `AI_RATE_LIMIT_MAX=25`
- `AI_RATE_LIMIT_WINDOW=60`

No OpenAI API, OpenAI billing, or paid API subscription is used or required.

## 2. Backend Architecture (`services/assistant_service.py`, `routes/assistant_routes.py`)

- **Official Google Gen AI SDK (`_call_gemini_llm`)**:
  - Uses `google.genai.Client(api_key=Config.GEMINI_API_KEY, http_options=types.HttpOptions(timeout=Config.AI_TIMEOUT_SECONDS * 1000))` and `client.models.generate_content(...)`.
- **PII Minimization (`_sanitize_context_for_ai`)**:
  - Before calling Google Gemini, student personal identifiers (`full_name`, `usn`, `email`, etc.) are stripped from the context payload; only role, department name, semester, aggregate counts, and application UID/status are shared.
- **Role-Aware Live Context (`get_role_live_context`)**:
  - Preserves all four authenticated roles (`student`, `hod`, `principal`, `admin`) plus `public`, using parameterized SQL queries scoped to the logged-in user/department.
- **Timeout, Quota & Model Availability Handling**:
  - **Timeout / Network Errors**: Caught cleanly, logged via `log_app_error`, and falls back to `faq_fallback_on_error`.
  - **Free-Tier Quota Exhaustion (`429` / `RESOURCE_EXHAUSTED`)**: Caught gracefully, logged without exposing the key, and falls back to `faq_fallback_quota_exhausted`.
  - **Model Unavailable (`404` / `NOT_FOUND`)**: Never silently switches to a paid model. Inspects available models via `client.models.list()`, logs them for diagnostics, and falls back to `faq_fallback_model_unavailable`. If `gemini-3.1-flash-lite` is unavailable for your key/region, check your Google AI Studio free-tier model list (for example, `gemini-2.5-flash-lite` or `gemini-2.5-flash`) and update `GEMINI_MODEL` in `.env`.
- **Configurable Rate Limiting (`routes/assistant_routes.py`)**:
  - `POST /api/assistant/chat` uses `@rate_limit(scope="ai_assistant", max_requests=Config.AI_RATE_LIMIT_MAX, window_seconds=Config.AI_RATE_LIMIT_WINDOW)`.

## 3. Chatbot Test Results

- **Automated Pytest Suite (`.\.venv\Scripts\python.exe -m pytest -v`)**: **24 passed** (`tests/test_assistant.py`, `tests/test_certificate_latex.py`, `tests/test_workflows.py`), including mocked `google-genai` tests for:
  - `gemini_connected` response + verification that student name/USN PII is omitted from the Gemini system prompt.
  - `faq_fallback_quota_exhausted` on `429 RESOURCE_EXHAUSTED`.
  - `faq_fallback_model_unavailable` on `404 NOT_FOUND` (without switching to a paid model).
  - `faq_fallback_on_error` on timeout/network errors.
  - `faq_fallback` when `GEMINI_API_KEY` is unset.
- **Actual Local Chatbot HTTP Request**: Tested against the running Flask server (`POST /api/assistant/chat` with CSRF token and `"How do I apply for a Bonafide Certificate?"`). With `GEMINI_API_KEY` unset in `.env`, the endpoint returned `200 OK` in `faq_fallback` mode with the step-by-step Bonafide application instructions. Once a valid free-tier `GEMINI_API_KEY` is added to `.env`, requests route through `google-genai` (`gemini_connected`).
