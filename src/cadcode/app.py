"""Local web app: a form generated from a part's `Params`, beside a live preview."""

import importlib
import shlex
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Literal, NamedTuple, get_args, get_origin

from build123d import Part
from fastapi.responses import RedirectResponse
from nicegui import app, run, ui
from nicegui.elements.mixins.validation_element import ValidationElement
from ocp_vscode import Camera, show
from pydantic import ValidationError
from pydantic.fields import FieldInfo

from cadcode.assembly import assemblies, build_assembly
from cadcode.export import FORMATS, export, file_stem, params_record
from cadcode.part import (
    PartParams,
    changed_params,
    load_part,
    make_params,
    part_names,
)
from cadcode.shapes import as_part

HOST = "127.0.0.1"  # this machine only (WSL forwards it to Windows)
VIEWER_CONNECT_S = 0.5  # the viewer drops models sent before its page has connected


def field_input(name: str, field: FieldInfo, default: Any) -> Any:
    """The form control that suits a parameter's type."""
    if field.annotation is bool:
        control = ui.switch(name, value=default)
    elif get_origin(field.annotation) is Literal:
        control = ui.select(list(get_args(field.annotation)), label=name, value=default)
    elif field.annotation is int or field.annotation is float:
        control = ui.number(name, value=default).props("debounce=300")
    else:
        control = ui.input(name, value=str(default)).props("debounce=300")
    if field.description:
        control.props["hint"] = field.description
    return control.classes("w-full")


class Built(NamedTuple):
    part: Part
    stem: str
    record: str | None
    command: str


class Failed(NamedTuple):
    message: str
    fields: dict[str, str]  # what's wrong with particular parameters, by dotted name


def build_and_show(
    name: str, values: dict[str, Any], viewer_port: int, camera: Camera, assembly: str = ""
) -> Built | Failed:
    """Build a part, and show it or one of its assemblies. Returns why, if it can't be built.

    Runs in a worker process, so a slow build doesn't freeze the page.
    """
    try:
        module = importlib.reload(load_part(name))  # the worker outlives code edits
        params = make_params(module.Params, values)
        part = module.build(params)
        part.label = name
        shown = build_assembly(module, assembly, params) if assembly else part
        show(shown, names=[shown.label], port=viewer_port, reset_camera=camera)
    except ValidationError as error:
        lines: list[str] = []
        fields: dict[str, str] = {}
        for e in error.errors():
            key = ".".join(map(str, e["loc"]))  # empty for a check across parameters
            message = e["msg"].removeprefix("Value error, ")
            lines.append(f"{key}: {message}" if key else message)
            if key:
                fields[key] = message
        return Failed("\n".join(lines), fields)
    except Exception as error:  # the kernel raises all sorts for impossible geometry
        return Failed(f"build failed: {error}", {})
    changed = [f"-s {shlex.quote(f'{k}={v}')}" for k, v in changed_params(params).items()]
    result = as_part(part)  # a fresh wrapper: the builder's history can't be pickled
    result.label = name
    command = " ".join(["uv run cad build", name, *changed])
    return Built(result, file_stem(name, params), params_record(name, params), command)


class Form(NamedTuple):
    controls: dict[str, Any]  # by dotted name
    groups: dict[str, ui.expansion]  # likewise

    def show_errors(self, errors: dict[str, str]) -> None:
        """Mark what's wrong, by dotted name, and open the groups it's in."""
        for key, control in self.controls.items():
            if isinstance(control, ValidationElement):
                control.error = errors.get(key)
        for name, group in self.groups.items():
            if any(f"{key}.".startswith(f"{name}.") for key in errors):
                group.open()


def parameter_form(params: PartParams, prefix: str = "") -> Form:
    """A control per parameter, and below them a section for each group, folded away."""
    form = Form({}, {})
    members = [
        (name, field, getattr(params, name)) for name, field in type(params).model_fields.items()
    ]
    for name, field, value in members:
        if not isinstance(value, PartParams):
            form.controls[prefix + name] = field_input(name, field, value)
    for name, _, value in members:
        if isinstance(value, PartParams):
            about = (type(value).__doc__ or "").partition("\n")[0]
            with ui.expansion(name, caption=about).classes("w-full border rounded") as section:
                inner = parameter_form(value, f"{prefix}{name}.")
            form.groups[prefix + name] = section
            form.controls.update(inner.controls)
            form.groups.update(inner.groups)
    return form


def part_page(name: str, viewer_port: int) -> None:
    module = importlib.reload(load_part(name))  # pick up code edits on refresh
    built: list[Built] = []  # the latest good build, if it matches the form
    pending: list[Camera] = []  # a build that the form is waiting for
    running = False

    def show_busy(busy: bool) -> None:
        building.set_visibility(busy)
        progress.set_visibility(busy)

    def show_result(result: Built | Failed) -> None:
        failed = isinstance(result, Failed)
        errors = result.fields if isinstance(result, Failed) else {}
        form.show_errors(errors)
        failure.set_visibility(failed)
        problem.set_text(result.message if isinstance(result, Failed) else "")
        command.set_text(result.command if isinstance(result, Built) else "")

    async def rebuild(camera: Camera = Camera.KEEP) -> None:
        nonlocal running
        if Camera.RESET in pending:
            camera = Camera.RESET
        pending[:] = [camera]
        built.clear()
        for button in buttons:
            button.set_enabled(False)
        if running:
            return  # the running loop picks this up
        running = True
        result: Built | Failed = Failed("", {})
        failure.set_visibility(False)
        command.set_text("")
        show_busy(True)
        try:
            while pending:  # edits made during a build collapse into one more
                values = {key: control.value for key, control in form.controls.items()}
                camera = pending.pop()
                try:
                    result = await run.cpu_bound(
                        build_and_show, name, values, viewer_port, camera, shown.value
                    )
                except Exception as error:  # such as the kernel crashing the worker
                    result = Failed(f"build failed: {error}", {})
        finally:
            running = False
            show_busy(False)
        if isinstance(result, Built):
            built.append(result)
        show_result(result)
        for button in buttons:
            button.set_enabled(bool(built))

    async def download(button: ui.button, suffix: str) -> None:
        latest = built[0]
        button.props("loading")
        try:
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / f"{latest.stem}.{suffix}"
                await run.cpu_bound(export, latest.part, path)
                ui.download.content(path.read_bytes(), path.name)
            if latest.record:
                ui.download.content(latest.record, f"{latest.stem}.json")
        except Exception as error:
            ui.notify(f"{suffix} export failed: {error}", type="negative")
        finally:
            button.props(remove="loading")

    ui.query(".nicegui-content").classes("p-0")
    with ui.row(wrap=False).classes("w-full h-screen gap-0"):
        with ui.column(wrap=False).classes("w-80 h-full gap-0 shrink-0"):
            with ui.column(wrap=False).classes("w-full grow min-h-0 p-4 overflow-auto"):
                ui.select(
                    part_names(),
                    label="Part",
                    value=name,
                    on_change=lambda e: ui.navigate.to(f"/{e.value}"),
                ).classes("w-full")
                # Only the preview changes: exports are always of the part alone.
                shown = ui.select(
                    {"": "The part alone", **{a: a for a in assemblies(module)}},
                    label="Preview",
                    value="",
                    on_change=lambda: rebuild(Camera.RESET),
                ).classes("w-full")
                shown.set_visibility(bool(assemblies(module)))
                form = parameter_form(module.Params())
            # Outside the scrolling form, so that feedback is always in view.
            with ui.column().classes("w-full p-4 border-t"):
                with ui.row().classes("items-center") as building:
                    ui.spinner()
                    ui.label("Updating preview…")
                with ui.column().classes(
                    "w-full gap-1 p-2 rounded bg-red-1 text-negative max-h-48 overflow-auto"
                ) as failure:
                    ui.label("Build failed").classes("text-bold")
                    problem = ui.label().classes("whitespace-pre-line break-words w-full")
                    ui.label("The preview shows the last successful build.").classes("text-xs")
                failure.set_visibility(False)
                with ui.row():
                    buttons = [ui.button(suffix) for suffix in FORMATS]
                    for button, suffix in zip(buttons, FORMATS, strict=True):
                        button.on_click(lambda _, b=button, s=suffix: download(b, s))
                        button.set_enabled(False)  # until there's a build to export
                command = ui.label().classes("font-mono text-xs select-all break-all")
        with ui.column().classes("grow h-full relative gap-0"):
            viewer = ui.element("iframe").props(f'src="http://localhost:{viewer_port}/viewer"')
            viewer.classes("w-full h-full border-0")
            progress = ui.linear_progress(show_value=False).props("indeterminate")
            progress.classes("absolute top-0 left-0")

    for control in form.controls.values():
        control.on_value_change(lambda: rebuild())
    viewer.on("load", lambda: ui.timer(VIEWER_CONNECT_S, lambda: rebuild(Camera.RESET), once=True))


def serve(port: int) -> None:
    with socket.socket() as probe:  # a free port, so VS Code's viewer can keep its own
        probe.bind((HOST, 0))
        viewer_port = probe.getsockname()[1]
    viewer = subprocess.Popen(
        [sys.executable, "-m", "ocp_viewer", "--host", HOST, "--port", str(viewer_port)],
        stdout=subprocess.DEVNULL,
    )

    @app.get("/")
    def index() -> RedirectResponse:
        return RedirectResponse(f"/{part_names()[0]}")

    @ui.page("/{name}")
    def page(name: str) -> None:
        if name in part_names():
            part_page(name, viewer_port)
        else:
            ui.label(f"No part called {name}")

    try:
        ui.run(host=HOST, port=port, title="cadcode", reload=False, show=False)
    except KeyboardInterrupt:  # Ctrl+C is the normal way to stop
        pass
    finally:
        viewer.terminate()
