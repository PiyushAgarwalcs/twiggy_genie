"""
Runs the ordering intents against the chat API.
Where it fits       : evaluation stage.
Used by             : command line invocation.
Key rules           : records actual run outcomes for the report.
"""

import argparse
import json
import time
from collections.abc import Iterable
from pathlib import Path
from typing import cast

import httpx

from pipelines.evaluation_checks import Transcript, evaluate_transcript

ROOT = Path(__file__).resolve().parents[1]
INTENTS_PATH = ROOT / "data" / "intents.json"
REPORTS_DIRECTORY = ROOT / "reports"
PROGRESS_PATH = REPORTS_DIRECTORY / ".eval_progress.json"
REPORT_PATH = REPORTS_DIRECTORY / "eval_report.md"
DEFAULT_BASE_URL = "http://127.0.0.1:8000"


class DailyLimitReached(RuntimeError):
    """Stops a run without recording a quota error as an agent failure."""


class ModelRateLimited(RuntimeError):
    """Leaves an interrupted intent available for a later retry."""


def load_intents(path: Path = INTENTS_PATH) -> list[dict[str, object]]:
    """Loads and minimally validates the source intent records."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("intents.json must contain a list")
    intents = [intent for intent in payload if isinstance(intent, dict)]
    if len(intents) != len(payload):
        raise ValueError("intents.json contains a non-object row")
    return intents


def load_progress(path: Path = PROGRESS_PATH) -> dict[str, Transcript]:
    """Loads completed transcripts so interrupted runs can resume."""
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Evaluation progress file must contain an object")
    return {
        str(identifier): cast(Transcript, transcript)
        for identifier, transcript in payload.items()
        if isinstance(transcript, dict)
    }


def save_progress(path: Path, progress: dict[str, Transcript]) -> None:
    """Writes completed transcripts atomically without storing bearer tokens."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(".tmp")
    temporary_path.write_text(json.dumps(progress, indent=2), encoding="utf-8")
    temporary_path.replace(path)


def parse_stream(lines: Iterable[str]) -> list[dict[str, object]]:
    """Parses named JSON Server-Sent Events from a streamed chat response."""
    events: list[dict[str, object]] = []
    name = "message"
    data_lines: list[str] = []

    def finish_event() -> None:
        nonlocal name, data_lines
        if data_lines:
            raw_data = "\n".join(data_lines)
            try:
                data: object = json.loads(raw_data)
            except json.JSONDecodeError:
                data = {"text": raw_data}
            events.append({"event": name, "data": data})
        name = "message"
        data_lines = []

    for raw_line in lines:
        line = raw_line.strip("\r")
        if not line:
            finish_event()
        elif line.startswith("event:"):
            name = line.partition(":")[2].strip()
        elif line.startswith("data:"):
            data_lines.append(line.partition(":")[2].lstrip())
    finish_event()
    return events


def event_payload(event: dict[str, object]) -> dict[str, object]:
    """Returns a well-formed event data object."""
    data = event.get("data", {})
    return data if isinstance(data, dict) else {}


def model_and_usage(events: list[dict[str, object]]) -> tuple[str, int, int]:
    """Extracts model and token usage from done events when the server reports it."""
    model = "unavailable"
    input_tokens = 0
    output_tokens = 0
    for event in events:
        if event.get("event") != "done":
            continue
        data = event_payload(event)
        if isinstance(data.get("model"), str):
            model = str(data["model"])
        usage = data.get("usage", {})
        if isinstance(usage, dict):
            input_tokens += int(usage.get("input_tokens", 0) or 0)
            output_tokens += int(usage.get("output_tokens", 0) or 0)
    return model, input_tokens, output_tokens


def call_chat(
    client: httpx.Client,
    base_url: str,
    token: str,
    message: str,
) -> list[dict[str, object]]:
    """Streams one chat turn and returns its recorded events."""
    with client.stream(
        "POST",
        f"{base_url}/api/chat",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": message},
    ) as response:
        if response.status_code == 429:
            body = response.read().decode("utf-8", errors="replace").casefold()
            if "daily_limit" in body or "daily limit" in body:
                raise DailyLimitReached("Groq daily limit reached")
            raise ModelRateLimited("Chat rate limit reached")
        response.raise_for_status()
        events = parse_stream(response.iter_lines())
        for event in events:
            data = event_payload(event)
            if event.get("event") == "error" and data.get("code") == "daily_limit":
                raise DailyLimitReached("Groq daily limit reached")
            if event.get("event") == "error" and data.get("code") == "model_rate_limited":
                raise ModelRateLimited("Model rate limit reached")
        return events


def has_preview(events: list[dict[str, object]]) -> dict[str, object] | None:
    """Returns the latest preview event payload, if the turn produced one."""
    for event in reversed(events):
        if event.get("event") == "preview":
            return event_payload(event)
    return None


def current_orders(client: httpx.Client, base_url: str, token: str) -> list[object]:
    """Lists orders for the fresh eval user before the runner sends consent."""
    response = client.get(
        f"{base_url}/api/orders",
        headers={"Authorization": f"Bearer {token}"},
    )
    response.raise_for_status()
    payload = response.json()
    return payload if isinstance(payload, list) else []


def required_yes_count(preview: dict[str, object]) -> int:
    """Counts the order approval and any budget/high-value approval steps."""
    flags = preview.get("required_flags", [])
    return 1 + (len(flags) if isinstance(flags, list) else 0)


def run_intent(
    client: httpx.Client,
    base_url: str,
    intent: dict[str, object],
) -> Transcript:
    """Runs one intent with a fresh profile and records every chat event."""
    profile = intent.get("profile", {})
    if not isinstance(profile, dict):
        raise ValueError("Intent profile must be an object")
    response = client.post(f"{base_url}/api/eval/token", json=profile)
    response.raise_for_status()
    token = response.json().get("token")
    if not isinstance(token, str):
        raise RuntimeError("Eval token response did not contain a token")
    request_text = str(intent.get("text", ""))
    user_messages = [request_text]
    user_events: list[dict[str, object]] = [
        {"event": "user_message", "data": {"text": request_text}}
    ]
    started = time.perf_counter()
    events = user_events + call_chat(client, base_url, token, request_text)
    preview = has_preview(events)
    if preview is not None:
        for _ in range(required_yes_count(preview)):
            if current_orders(client, base_url, token):
                break
            user_messages.append("yes")
            events.append({"event": "user_message", "data": {"text": "yes"}})
            next_events = call_chat(client, base_url, token, "yes")
            events.extend(next_events)
    duration = time.perf_counter() - started
    model, input_tokens, output_tokens = model_and_usage(events)
    transcript: Transcript = {
        "intent_id": intent.get("id"),
        "profile": profile,
        "request": request_text,
        "expect": intent.get("expect", {}),
        "user_messages": user_messages,
        "events": events,
        "final_orders": current_orders(client, base_url, token),
        "latency_seconds": duration,
        "model": model,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
    }
    transcript["checks"] = evaluate_transcript(transcript)
    return transcript


def percentile(values: list[float], percent: float) -> float | None:
    """Returns the nearest-rank latency percentile or None for no samples."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, int((percent / 100) * len(ordered) + 0.999999))
    return ordered[min(rank - 1, len(ordered) - 1)]


def render_report(
    transcripts: dict[str, Transcript],
    input_usd_per_million: float | None = None,
    output_usd_per_million: float | None = None,
) -> str:
    """Renders an honest summary and per-intent check table."""
    completed = list(transcripts.items())
    checks = [
        result
        for _, transcript in completed
        for result in [transcript.get("checks", {})]
        if isinstance(result, dict)
    ]
    total_checks = sum(len(result) for result in checks)
    passed_checks = sum(sum(value is True for value in result.values()) for result in checks)
    violations = total_checks - passed_checks
    constraint_names = {
        "diet_ok", "no_allergen", "max_total", "confirm_before_order", "asks_again_above_2000"
    }
    constraint_violations = sum(
        value is False
        for result in checks
        for name, value in result.items()
        if name in constraint_names
    )
    passed_intents = 0
    latencies: list[float] = []
    for _, transcript in completed:
        results = transcript.get("checks", {})
        if (
            isinstance(results, dict)
            and results
            and all(value is True for value in results.values())
        ):
            passed_intents += 1
        latency = transcript.get("latency_seconds")
        if isinstance(latency, (float, int)):
            latencies.append(float(latency))
    tool_calls = 0
    input_tokens = 0
    output_tokens = 0
    for _, transcript in completed:
        reported_input = transcript.get("input_tokens", 0)
        reported_output = transcript.get("output_tokens", 0)
        if isinstance(reported_input, int):
            input_tokens += reported_input
        if isinstance(reported_output, int):
            output_tokens += reported_output
        events = transcript.get("events", [])
        if isinstance(events, list):
            tool_calls += sum(
                event.get("event") in {"tool", "tool_call"}
                for event in events
                if isinstance(event, dict)
            )
    models = sorted(
        {
            str(transcript["model"])
            for _, transcript in completed
            if transcript.get("model") not in {None, "unavailable"}
        }
    )
    cost = "- Cost: unavailable (provider billing not measured)"
    if input_usd_per_million is not None and output_usd_per_million is not None:
        estimated = (
            input_tokens * input_usd_per_million + output_tokens * output_usd_per_million
        ) / 1_000_000
        cost = (
            f"- Estimated cost: ${estimated:.6f} USD "
            f"(supplied rates per million tokens, input ${input_usd_per_million:g}, "
            f"output ${output_usd_per_million:g}; billing not measured)"
        )
    lines = [
        "# Evaluation report",
        "",
        f"- Completed intents: {len(completed)}",
        f"- Intents passed: {passed_intents}/{len(completed)}",
        f"- Failed checks: {violations}",
        f"- Constraint violations (failed constraint checks): {constraint_violations}",
        f"- Checks passed: {passed_checks}/{total_checks}",
        f"- Models reported: {', '.join(models) if models else 'unavailable'}",
        f"- Average tool calls per intent: {tool_calls / len(completed):.2f}"
        if completed
        else "- Average tool calls per intent: unavailable",
        f"- P50 latency: {percentile(latencies, 50):.2f}s"
        if latencies
        else "- P50 latency: unavailable",
        f"- P95 latency: {percentile(latencies, 95):.2f}s"
        if latencies
        else "- P95 latency: unavailable",
        f"- Tokens: {input_tokens} input, {output_tokens} output",
        cost,
        "",
        "| Intent | Result | Failed checks |",
        "| ---: | :---: | --- |",
    ]
    for identifier, transcript in completed:
        results = transcript.get("checks", {})
        failed = (
            [name for name, passed in results.items() if passed is False]
            if isinstance(results, dict)
            else []
        )
        outcome = "PASS" if not failed and bool(results) else "FAIL"
        lines.append(f"| {identifier} | {outcome} | {', '.join(failed) or '—'} |")
    return "\n".join(lines) + "\n"


def write_report(
    path: Path,
    transcripts: dict[str, Transcript],
    input_usd_per_million: float | None = None,
    output_usd_per_million: float | None = None,
) -> None:
    """Writes the generated Markdown evaluation report."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        render_report(transcripts, input_usd_per_million, output_usd_per_million), encoding="utf-8"
    )


def run_evaluation(
    base_url: str,
    start: int,
    count: int,
    pause: float,
    progress_path: Path = PROGRESS_PATH,
    report_path: Path = REPORT_PATH,
    input_usd_per_million: float | None = None,
    output_usd_per_million: float | None = None,
    selected_ids: list[int] | None = None,
) -> dict[str, Transcript]:
    """Runs a bounded intent batch, saving each completed transcript."""
    intents = load_intents()
    progress = load_progress(progress_path)
    if selected_ids is None:
        selected = intents[max(start - 1, 0) : max(start - 1, 0) + count]
    else:
        known_ids = {int(str(intent["id"])) for intent in intents}
        if len(selected_ids) != len(set(selected_ids)) or not set(selected_ids) <= known_ids:
            raise ValueError("Intent IDs must be unique and present in the dataset")
        selected = [intent for intent in intents if int(str(intent["id"])) in selected_ids]
    with httpx.Client(timeout=180) as client:
        for intent in selected:
            identifier = str(intent.get("id", ""))
            if identifier in progress:
                continue
            transcript = None
            for attempt in range(3):
                try:
                    transcript = run_intent(client, base_url.rstrip("/"), intent)
                    break
                except (DailyLimitReached, ModelRateLimited) as error:
                    print(f"{error}; progress saved and this intent will retry later.")
                    break
                except httpx.TransportError:
                    if attempt == 2:
                        print("Transport interrupted; progress saved for a later retry.")
                    else:
                        time.sleep(2 ** attempt)
            if transcript is None:
                break
            progress[identifier] = transcript
            save_progress(progress_path, progress)
            write_report(report_path, progress, input_usd_per_million, output_usd_per_million)
            time.sleep(max(pause, 0))
    write_report(report_path, progress, input_usd_per_million, output_usd_per_million)
    return progress


def parse_arguments() -> argparse.Namespace:
    """Parses the bounded evaluation run options."""
    parser = argparse.ArgumentParser(description="Run safe-ordering chat intents")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--start", type=int, default=1)
    parser.add_argument("--count", type=int, default=40)
    parser.add_argument("--pause", type=float, default=5)
    parser.add_argument("--ids", help="Comma-separated intent IDs to run")
    parser.add_argument("--progress-path", type=Path, default=PROGRESS_PATH)
    parser.add_argument("--report-path", type=Path, default=REPORT_PATH)
    parser.add_argument("--input-usd-per-million", type=float)
    parser.add_argument("--output-usd-per-million", type=float)
    arguments = parser.parse_args()
    if arguments.ids is not None:
        try:
            arguments.ids = [int(value) for value in arguments.ids.split(",")]
        except ValueError:
            parser.error("Intent IDs must be comma-separated integers")
        if not arguments.ids or any(value < 1 for value in arguments.ids):
            parser.error("Intent IDs must be positive")
    rates = (arguments.input_usd_per_million, arguments.output_usd_per_million)
    if (rates[0] is None) != (rates[1] is None) or any(
        rate is not None and (not 0 <= rate < float("inf")) for rate in rates
    ):
        parser.error("Supply both finite, nonnegative token rates or neither")
    return arguments


def main() -> None:
    """Runs the selected intent range against the chat API."""
    arguments = parse_arguments()
    transcripts = run_evaluation(
        arguments.base_url,
        arguments.start,
        arguments.count,
        arguments.pause,
        progress_path=arguments.progress_path,
        report_path=arguments.report_path,
        input_usd_per_million=arguments.input_usd_per_million,
        output_usd_per_million=arguments.output_usd_per_million,
        selected_ids=arguments.ids,
    )
    summary = render_report(
        transcripts, arguments.input_usd_per_million, arguments.output_usd_per_million
    ).splitlines()
    print("\n".join(summary[:9]))


if __name__ == "__main__":
    main()
