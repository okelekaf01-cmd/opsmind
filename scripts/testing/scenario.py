from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx


class ScenarioError(RuntimeError):
    pass


class ScenarioDefinitionError(ScenarioError):
    pass


class ScenarioExecutionError(ScenarioError):
    pass


@dataclass(frozen=True, slots=True)
class ScenarioDefinition:
    name: str
    description: str
    variables: Mapping[str, Any]
    required_variables: tuple[str, ...]
    steps: tuple[Mapping[str, Any], ...]
    cleanup: tuple[Mapping[str, Any], ...]
    source: Path | None = None


@dataclass(frozen=True, slots=True)
class SseEvent:
    event: str
    data: Any
    raw_data: str


@dataclass(frozen=True, slots=True)
class StepResult:
    name: str
    method: str
    path: str
    status_code: int
    duration_ms: float
    cleanup: bool = False


@dataclass(frozen=True, slots=True)
class ScenarioResult:
    name: str
    steps: tuple[StepResult, ...]
    duration_ms: float
    variables: Mapping[str, Any] = field(repr=False)


_VARIABLE_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_.-]*)\}")
_FULL_VARIABLE_PATTERN = re.compile(r"^\$\{([A-Za-z_][A-Za-z0-9_.-]*)\}$")
_TYPE_NAMES: dict[str, type | tuple[type, ...]] = {
    "array": list,
    "boolean": bool,
    "integer": int,
    "number": (int, float),
    "object": dict,
    "string": str,
    "null": type(None),
}
_MISSING = object()


def load_scenario(path: str | Path) -> ScenarioDefinition:
    source = Path(path)
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ScenarioDefinitionError(f"cannot load scenario {source}: {exc}") from exc
    return scenario_from_mapping(payload, source=source)


def scenario_from_mapping(
    payload: Mapping[str, Any],
    *,
    source: Path | None = None,
) -> ScenarioDefinition:
    if not isinstance(payload, Mapping):
        raise ScenarioDefinitionError("scenario root must be an object")

    name = str(payload.get("name") or "").strip()
    if not name:
        raise ScenarioDefinitionError("scenario.name is required")

    variables = payload.get("variables") or {}
    required_variables = payload.get("required_variables") or []
    steps = payload.get("steps")
    cleanup = payload.get("cleanup") or []
    if not isinstance(variables, Mapping):
        raise ScenarioDefinitionError("scenario.variables must be an object")
    if not _is_string_sequence(required_variables):
        raise ScenarioDefinitionError("scenario.required_variables must be a string array")
    if not isinstance(steps, list) or not steps:
        raise ScenarioDefinitionError("scenario.steps must be a non-empty array")
    if not isinstance(cleanup, list):
        raise ScenarioDefinitionError("scenario.cleanup must be an array")

    normalized_steps = tuple(_validate_step(step, cleanup=False) for step in steps)
    normalized_cleanup = tuple(_validate_step(step, cleanup=True) for step in cleanup)
    return ScenarioDefinition(
        name=name,
        description=str(payload.get("description") or "").strip(),
        variables=dict(variables),
        required_variables=tuple(required_variables),
        steps=normalized_steps,
        cleanup=normalized_cleanup,
        source=source,
    )


def _is_string_sequence(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def _validate_step(step: Any, *, cleanup: bool) -> Mapping[str, Any]:
    label = "cleanup step" if cleanup else "step"
    if not isinstance(step, Mapping):
        raise ScenarioDefinitionError(f"{label} must be an object")
    name = str(step.get("name") or "").strip()
    request = step.get("request")
    if not name:
        raise ScenarioDefinitionError(f"{label}.name is required")
    if not isinstance(request, Mapping):
        raise ScenarioDefinitionError(f"{label} {name!r} requires request")
    if not str(request.get("method") or "").strip():
        raise ScenarioDefinitionError(f"{label} {name!r} requires request.method")
    if not str(request.get("path") or "").strip():
        raise ScenarioDefinitionError(f"{label} {name!r} requires request.path")
    if "expect" in step and not isinstance(step["expect"], Mapping):
        raise ScenarioDefinitionError(f"{label} {name!r} expect must be an object")
    if "capture" in step and not isinstance(step["capture"], Mapping):
        raise ScenarioDefinitionError(f"{label} {name!r} capture must be an object")
    if "if_variables" in step and not _is_string_sequence(step["if_variables"]):
        raise ScenarioDefinitionError(f"{label} {name!r} if_variables must be a string array")
    return dict(step)


class ScenarioRunner:
    def __init__(self, client: httpx.Client) -> None:
        self._client = client

    def run(
        self,
        scenario: ScenarioDefinition,
        *,
        variables: Mapping[str, Any] | None = None,
        on_step: Callable[[StepResult], None] | None = None,
    ) -> ScenarioResult:
        context = dict(scenario.variables)
        context.update(dict(variables or {}))
        missing = [name for name in scenario.required_variables if name not in context]
        if missing:
            raise ScenarioDefinitionError(
                "missing required scenario variables: " + ", ".join(sorted(missing))
            )

        started = time.perf_counter()
        results: list[StepResult] = []
        primary_error: ScenarioError | None = None
        try:
            for step in scenario.steps:
                result = self._execute_step(step, context, cleanup=False)
                results.append(result)
                if on_step:
                    on_step(result)
        except ScenarioError as exc:
            primary_error = exc

        cleanup_errors: list[str] = []
        for step in scenario.cleanup:
            required = step.get("if_variables") or []
            if any(name not in context for name in required):
                continue
            try:
                result = self._execute_step(step, context, cleanup=True)
                results.append(result)
                if on_step:
                    on_step(result)
            except ScenarioError as exc:
                cleanup_errors.append(str(exc))

        if primary_error is not None:
            if cleanup_errors:
                raise ScenarioExecutionError(
                    f"{primary_error}; cleanup also failed: {'; '.join(cleanup_errors)}"
                ) from primary_error
            raise primary_error
        if cleanup_errors:
            raise ScenarioExecutionError("cleanup failed: " + "; ".join(cleanup_errors))

        return ScenarioResult(
            name=scenario.name,
            steps=tuple(results),
            duration_ms=(time.perf_counter() - started) * 1000,
            variables=dict(context),
        )

    def _execute_step(
        self,
        step: Mapping[str, Any],
        context: dict[str, Any],
        *,
        cleanup: bool,
    ) -> StepResult:
        name = str(step["name"])
        request_spec = render_template(step["request"], context)
        method = str(request_spec["method"]).upper()
        path = str(request_spec["path"])
        request_kwargs: dict[str, Any] = {}
        for source_key, target_key in (
            ("headers", "headers"),
            ("query", "params"),
            ("json", "json"),
            ("data", "data"),
            ("content", "content"),
            ("timeout_seconds", "timeout"),
        ):
            if source_key in request_spec:
                request_kwargs[target_key] = request_spec[source_key]

        started = time.perf_counter()
        try:
            with ExitStack() as stack:
                if "files" in request_spec:
                    request_kwargs["files"] = _open_request_files(request_spec["files"], stack)
                response = self._client.request(method, path, **request_kwargs)
        except httpx.HTTPError as exc:
            raise ScenarioExecutionError(f"step {name!r} request failed: {exc}") from exc
        duration_ms = (time.perf_counter() - started) * 1000

        expect = render_template(step.get("expect") or {"status": 200}, context)
        _assert_response(name, response, expect, duration_ms)
        for variable_name, source in (step.get("capture") or {}).items():
            context[str(variable_name)] = _capture_response_value(response, str(source))

        return StepResult(
            name=name,
            method=method,
            path=path,
            status_code=response.status_code,
            duration_ms=duration_ms,
            cleanup=cleanup,
        )


def _open_request_files(files: Any, stack: ExitStack) -> dict[str, Any]:
    if not isinstance(files, Mapping):
        raise ScenarioDefinitionError("request.files must be an object")
    opened: dict[str, Any] = {}
    for field_name, value in files.items():
        if isinstance(value, str):
            path = Path(value)
            content_type = "application/octet-stream"
        elif isinstance(value, Mapping):
            path = Path(str(value.get("path") or ""))
            content_type = str(value.get("content_type") or "application/octet-stream")
        else:
            raise ScenarioDefinitionError(f"request.files.{field_name} must be a path or object")
        if not path.is_file():
            raise ScenarioDefinitionError(f"upload file does not exist: {path}")
        handle = stack.enter_context(path.open("rb"))
        opened[str(field_name)] = (path.name, handle, content_type)
    return opened


def render_template(value: Any, variables: Mapping[str, Any]) -> Any:
    if isinstance(value, str):
        full_match = _FULL_VARIABLE_PATTERN.match(value)
        if full_match:
            return _require_variable(full_match.group(1), variables)

        def replace(match: re.Match[str]) -> str:
            return str(_require_variable(match.group(1), variables))

        return _VARIABLE_PATTERN.sub(replace, value)
    if isinstance(value, list):
        return [render_template(item, variables) for item in value]
    if isinstance(value, Mapping):
        return {key: render_template(item, variables) for key, item in value.items()}
    return value


def _require_variable(name: str, variables: Mapping[str, Any]) -> Any:
    if name not in variables:
        raise ScenarioDefinitionError(f"scenario variable is not defined: {name}")
    return variables[name]


def _assert_response(
    step_name: str,
    response: httpx.Response,
    expect: Mapping[str, Any],
    duration_ms: float,
) -> None:
    expected_status = expect.get("status", 200)
    allowed_statuses = (
        [expected_status] if isinstance(expected_status, int) else list(expected_status)
    )
    if response.status_code not in allowed_statuses:
        raise ScenarioExecutionError(
            f"step {step_name!r}: expected status {allowed_statuses}, "
            f"got {response.status_code}; body={_safe_body_preview(response)}"
        )

    max_duration_ms = expect.get("max_duration_ms")
    if max_duration_ms is not None and duration_ms > float(max_duration_ms):
        raise ScenarioExecutionError(
            f"step {step_name!r}: took {duration_ms:.1f}ms, limit is {max_duration_ms}ms"
        )

    if "headers" in expect:
        for key, expected in expect["headers"].items():
            actual = response.headers.get(key, _MISSING)
            _assert_expected(f"header {key}", actual, expected)

    body_contains = expect.get("body_contains")
    if isinstance(body_contains, str):
        body_contains = [body_contains]
    for text in body_contains or []:
        if str(text) not in response.text:
            raise ScenarioExecutionError(
                f"step {step_name!r}: response body does not contain {text!r}"
            )

    if "json_contains" in expect or "json_paths" in expect:
        document = _response_json(response, step_name)
        if "json_contains" in expect:
            _assert_json_contains(document, expect["json_contains"], path="json")
        for path, expected in (expect.get("json_paths") or {}).items():
            try:
                actual = lookup_json_path(document, path)
            except KeyError:
                actual = _MISSING
            _assert_expected(f"json.{path}", actual, expected)

    if "sse_events" in expect:
        _assert_sse_events(step_name, parse_sse(response.text), expect["sse_events"])


def _safe_body_preview(response: httpx.Response) -> str:
    content_type = response.headers.get("content-type", "")
    if "json" not in content_type and "text" not in content_type:
        return f"<{len(response.content)} bytes>"
    preview = response.text.replace("\r", " ").replace("\n", " ")[:300]
    return preview or "<empty>"


def _response_json(response: httpx.Response, step_name: str) -> Any:
    try:
        return response.json()
    except ValueError as exc:
        raise ScenarioExecutionError(f"step {step_name!r}: response is not valid JSON") from exc


def _assert_json_contains(actual: Any, expected: Any, *, path: str) -> None:
    if isinstance(expected, Mapping):
        if not isinstance(actual, Mapping):
            raise ScenarioExecutionError(f"{path}: expected object, got {type(actual).__name__}")
        for key, value in expected.items():
            if key not in actual:
                raise ScenarioExecutionError(f"{path}: missing key {key!r}")
            _assert_json_contains(actual[key], value, path=f"{path}.{key}")
        return
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) < len(expected):
            raise ScenarioExecutionError(f"{path}: expected at least {len(expected)} list items")
        for index, value in enumerate(expected):
            _assert_json_contains(actual[index], value, path=f"{path}.{index}")
        return
    if actual != expected:
        raise ScenarioExecutionError(f"{path}: expected {expected!r}, got {actual!r}")


def _assert_expected(label: str, actual: Any, expected: Any) -> None:
    if isinstance(expected, Mapping) and any(str(key).startswith("$") for key in expected):
        exists = actual is not _MISSING
        if "$exists" in expected and exists is not bool(expected["$exists"]):
            raise ScenarioExecutionError(f"{label}: existence assertion failed")
        if not exists:
            return
        if "$equals" in expected and actual != expected["$equals"]:
            raise ScenarioExecutionError(
                f"{label}: expected {expected['$equals']!r}, got {actual!r}"
            )
        if "$matches" in expected and re.search(str(expected["$matches"]), str(actual)) is None:
            raise ScenarioExecutionError(
                f"{label}: value {actual!r} does not match {expected['$matches']!r}"
            )
        if "$in" in expected and actual not in expected["$in"]:
            raise ScenarioExecutionError(f"{label}: value {actual!r} is not in {expected['$in']!r}")
        if "$type" in expected:
            type_name = str(expected["$type"])
            expected_type = _TYPE_NAMES.get(type_name)
            if expected_type is None:
                raise ScenarioDefinitionError(f"unsupported type assertion: {type_name}")
            if not isinstance(actual, expected_type) or (
                type_name in {"integer", "number"} and isinstance(actual, bool)
            ):
                raise ScenarioExecutionError(
                    f"{label}: expected type {type_name}, got {type(actual).__name__}"
                )
        return

    if actual is _MISSING:
        raise ScenarioExecutionError(f"{label}: value is missing")
    if actual != expected:
        raise ScenarioExecutionError(f"{label}: expected {expected!r}, got {actual!r}")


def lookup_json_path(document: Any, path: str) -> Any:
    current = document
    if not path:
        return current
    for part in str(path).split("."):
        if isinstance(current, Mapping) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            raise KeyError(path)
    return current


def parse_sse(text: str) -> tuple[SseEvent, ...]:
    events: list[SseEvent] = []
    event_name = "message"
    data_lines: list[str] = []

    def flush() -> None:
        nonlocal event_name, data_lines
        if not data_lines and event_name == "message":
            return
        raw_data = "\n".join(data_lines)
        try:
            data = json.loads(raw_data)
        except json.JSONDecodeError:
            data = raw_data
        events.append(SseEvent(event=event_name, data=data, raw_data=raw_data))
        event_name = "message"
        data_lines = []

    for line in text.replace("\r\n", "\n").split("\n"):
        if not line:
            flush()
        elif line.startswith(":"):
            continue
        elif line.startswith("event:"):
            event_name = line[6:].strip()
        elif line.startswith("data:"):
            data_lines.append(line[5:].lstrip())
    flush()
    return tuple(events)


def _assert_sse_events(
    step_name: str,
    actual_events: Sequence[SseEvent],
    expected_events: Sequence[Any],
) -> None:
    cursor = 0
    for expected in expected_events:
        expected_name = expected if isinstance(expected, str) else expected.get("event")
        matched: SseEvent | None = None
        while cursor < len(actual_events):
            candidate = actual_events[cursor]
            cursor += 1
            if candidate.event == expected_name:
                matched = candidate
                break
        if matched is None:
            names = [event.event for event in actual_events]
            raise ScenarioExecutionError(
                f"step {step_name!r}: SSE event {expected_name!r} not found in order; got {names}"
            )
        if isinstance(expected, Mapping):
            if "data_contains" in expected:
                _assert_json_contains(
                    matched.data,
                    expected["data_contains"],
                    path=f"sse.{expected_name}",
                )
            for path, value in (expected.get("data_paths") or {}).items():
                try:
                    actual = lookup_json_path(matched.data, path)
                except KeyError:
                    actual = _MISSING
                _assert_expected(f"sse.{expected_name}.{path}", actual, value)


def _capture_response_value(response: httpx.Response, source: str) -> Any:
    if source == "text":
        return response.text
    if source.startswith("json."):
        return lookup_json_path(response.json(), source[5:])
    if source.startswith("header."):
        header_name = source[7:]
        if header_name not in response.headers:
            raise ScenarioExecutionError(f"cannot capture missing response header: {header_name}")
        return response.headers[header_name]
    if source.startswith("sse."):
        _, event_name, *path_parts = source.split(".")
        event = next((item for item in parse_sse(response.text) if item.event == event_name), None)
        if event is None:
            raise ScenarioExecutionError(f"cannot capture missing SSE event: {event_name}")
        return lookup_json_path(event.data, ".".join(path_parts)) if path_parts else event.data
    raise ScenarioDefinitionError(f"unsupported capture source: {source}")
