"""Local web app: a form generated from a part's `Params`, beside a live preview."""

import importlib
import shlex
import socket
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Literal, get_args, get_origin

from fastapi.responses import RedirectResponse
from nicegui import app, ui
from ocp_vscode import Camera, show
from pydantic import ValidationError
from pydantic.fields import FieldInfo

from cadcode.export import FORMATS, export, file_stem
from cadcode.part import load_part, part_names

HOST = "127.0.0.1"  # this machine only (WSL forwards it to Windows)
VIEWER_CONNECT_S = 0.5  # the viewer drops models sent before its page has connected


def field_input(name: str, field: FieldInfo) -> Any:
    """The form control that suits a parameter's type."""
    if field.annotation is bool:
        control = ui.switch(name, value=field.default)
    elif get_origin(field.annotation) is Literal:
        control = ui.select(list(get_args(field.annotation)), label=name, value=field.default)
    elif field.annotation in (int, float):
        control = ui.number(name, value=field.default).props("debounce=300")
    else:
        control = ui.input(name, value=str(field.default)).props("debounce=300")
    if field.description:
        control.props["hint"] = field.description
    return control.classes("w-full")


def part_page(name: str, viewer_port: int) -> None:
    module = importlib.reload(load_part(name))  # pick up code edits on refresh
    built: dict[str, Any] = {}  # the latest good params and part

    def rebuild(camera: Camera = Camera.KEEP) -> None:
        built.clear()
        command.set_text("")
        try:
            params = module.Params(**{key: control.value for key, control in controls.items()})
            part = module.build(params)
            part.label = name
            show(part, names=[name], port=viewer_port, reset_camera=camera)
        except ValidationError as error:
            message = "\n".join(
                ": ".join([*map(str, e["loc"]), e["msg"].removeprefix("Value error, ")])
                for e in error.errors()
            )
        except Exception as error:  # the kernel raises all sorts for impossible geometry
            message = f"build failed: {error}"
        else:
            message = ""
            built.update(params=params, part=part)
            changed = [
                f"-s {shlex.quote(f'{key}={value}')}"
                for key, value in params
                if value != module.Params.model_fields[key].default
            ]
            command.set_text(" ".join(["uv run cad build", name, *changed]))
        problem.set_text(message)
        for button in buttons:
            button.set_enabled(not message)

    def download(suffix: str) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / f"{file_stem(name, built['params'])}.{suffix}"
            export(built["part"], path)
            ui.download.content(path.read_bytes(), path.name)

    ui.query(".nicegui-content").classes("p-0")
    with ui.row(wrap=False).classes("w-full h-screen gap-0"):
        with ui.column().classes("w-80 h-full p-4 overflow-auto shrink-0"):
            ui.select(
                part_names(),
                label="Part",
                value=name,
                on_change=lambda e: ui.navigate.to(f"/{e.value}"),
            ).classes("w-full")
            controls = {k: field_input(k, f) for k, f in module.Params.model_fields.items()}
            problem = ui.label().classes("text-negative whitespace-pre-line")
            with ui.row():
                buttons = [
                    ui.button(suffix, on_click=lambda _, s=suffix: download(s))
                    for suffix in FORMATS
                ]
            command = ui.label().classes("font-mono text-xs select-all break-all")
        viewer = ui.element("iframe").props(f'src="http://localhost:{viewer_port}/viewer"')
        viewer.classes("grow h-full border-0")

    for control in controls.values():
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
