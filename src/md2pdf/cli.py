"""md2pdf CLI."""

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from importlib.metadata import version as metadata_version
from pathlib import Path
from time import time
from typing import Annotated, Any, List, Optional

try:
    import typer
    from typer.core import TyperCommand
except ModuleNotFoundError as err:
    raise RuntimeError(
        "Missing dependency: to use the CLI, you should install the `cli` extra first: "
        "`pip install md2pdf[cli]`"
    ) from err
from rich.console import Console
from rich.markup import escape
from rich.progress import (
    Progress,
    SpinnerColumn,
    TaskID,
    TextColumn,
    TimeElapsedColumn,
)
from watchfiles import watch as wf_watch

from .conf import CLI_WATCH_FORCE_POOLING
from .core import md2pdf
from .exceptions import ValidationError

logger = logging.getLogger(__name__)

cli = typer.Typer(name="md2pdf", no_args_is_help=True, pretty_exceptions_short=True)
console = Console()

# Raw command line arguments (in order) are stored in the click context meta
RAW_ARGS_META_KEY = "md2pdf.raw_args"

# Short options consuming a value (the others are flags: -t, -w, -V)
SHORT_VALUE_OPTIONS = {"i", "o", "c", "e", "C", "W"}
LONG_VALUE_OPTIONS = {
    "--input",
    "--input-images",
    "--output",
    "--css",
    "--extras",
    "--config",
    "--workers",
}


class OrderedArgsCommand(TyperCommand):
    """A command that keeps the raw argument order for position-aware options."""

    def parse_args(self, ctx: Any, args: list[str]) -> list[str]:
        """Store the raw arguments in the context before they get parsed."""
        ctx.meta[RAW_ARGS_META_KEY] = list(args)
        return super().parse_args(ctx, args)


def _iter_valued_options(args: list[str]):
    """Yield (option name, value) for each option taking a value, in order.

    Short options are yielded as "-i"-like names, long ones as "--input"-like names.
    """
    i = 0
    while i < len(args):
        arg = args[i]
        i += 1
        if arg == "--":
            return
        if arg.startswith("--"):
            name, sep, value = arg.partition("=")
            if name not in LONG_VALUE_OPTIONS:
                continue
            if not sep:
                if i >= len(args):
                    return
                value, i = args[i], i + 1
            yield name, value
        elif arg.startswith("-") and len(arg) > 1:
            # Short options, possibly clustered (-wi a.md) or attached (-ia.md)
            for pos, char in enumerate(arg[1:], start=1):
                if char not in SHORT_VALUE_OPTIONS:
                    continue
                value = arg[pos + 1 :]
                if not value:
                    if i >= len(args):
                        return
                    value, i = args[i], i + 1
                yield f"-{char}", value
                break


def pair_input_images(args: list[str]) -> list[Optional[Path]]:
    """Pair each --input with its --input-images folder, following argument order.

    Return one item per --input (in order): the folder given by --input-images, or
    None when the input has none of its own (the working directory is then used).

    The pairing is lenient:
    - an --input-images set before any --input applies to the next --input;
    - when an --input gets multiple --input-images, the last one wins.
    """
    pairs: list[Optional[Path]] = []
    pending: Optional[Path] = None
    for name, value in _iter_valued_options(args):
        if name in ("--input", "-i"):
            pairs.append(pending)
            pending = None
        elif name == "--input-images":
            if pairs:
                pairs[-1] = Path(value)
            else:
                pending = Path(value)
    return pairs


def parse_config(config: str) -> dict:
    """Parse configuration input as a JSON string."""
    try:
        parsed = json.loads(config)
    except json.decoder.JSONDecodeError as err:
        raise ValidationError(
            "Invalid input configuration string (should be valid JSON)"
        ) from err
    return parsed


def _run_with_progress(
    progress: Progress,
    task: TaskID,
    md_: Path,
    pdf: Path,
    css: Optional[Path] = None,
    extras: Optional[list[str]] = None,
    extras_config: Optional[dict] = None,
    template: bool = False,
    images: Optional[Path] = None,
):
    """A wrapper for md2pdf thread execution with task progress update."""
    progress.start_task(task)
    md2pdf(
        pdf,
        md=md_,
        css=css,
        base_url=Path(images).resolve() if images is not None else Path.cwd(),
        extras=extras if extras else None,
        extras_config=extras_config,
        render_template=template,
    )
    progress.update(task, completed=True)


def _start_threads(
    progress: Progress,
    workers: int,
    md: List[Path],
    pdf: Optional[Path] = None,
    css: Optional[Path] = None,
    extras: Optional[list[str]] = None,
    extras_config: Optional[dict] = None,
    template: bool = False,
    input_images: Optional[List[Optional[Path]]] = None,
) -> bool:
    """Run convertion in threads with progress."""
    started_at = time()
    tasks = []
    futures = []
    with progress:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for idx, md_ in enumerate(md):
                images = input_images[idx] if input_images else None
                pdf_ = md_.with_suffix(".pdf") if pdf is None else pdf
                task = progress.add_task(
                    "convert", md=md_, pdf=pdf_, total=1, start=False
                )
                future = pool.submit(
                    _run_with_progress,
                    progress,
                    task,
                    md_,
                    pdf_,
                    css,
                    extras,
                    extras_config,
                    template,
                    images,
                )
                tasks.append(task)
                futures.append((md_, future))

    failed = False
    for md_, future in futures:
        if (err := future.exception()) is not None:
            console.print(
                f"❌ Failed to convert [blue]{md_}[/blue]: {escape(str(err))}"
            )
            failed = True
    if not failed:
        console.print(
            f"🚀 Output files generated in [blue]{(time() - started_at):.3f}s[/]"
        )

    # Clean tasks
    for task in tasks:
        progress.remove_task(task)

    return not failed


def _get_progress(console: Console) -> Progress:
    """Get rich progress component."""
    return Progress(
        SpinnerColumn(finished_text="✅"),
        TextColumn(
            "Converting: [blue]{task.fields[md]}[/blue] "
            "→ [green]{task.fields[pdf]}[/green]"
        ),
        "·",
        TimeElapsedColumn(),
        console=console,
    )


def watcher_callback():
    """Dummy watcher callback used for testing."""


@cli.command(cls=OrderedArgsCommand, no_args_is_help=True)
def main(
    ctx: typer.Context,
    md: Annotated[
        Optional[list[Path]],
        typer.Option(
            "--input",
            "-i",
            help="Markdown source file path (can be used multiple times).",
            exists=True,
        ),
    ] = None,
    input_images: Annotated[
        Optional[list[Path]],
        typer.Option(
            "--input-images",
            help="Folder used to resolve relative images of the preceding --input "
            "(can be used multiple times, once per --input). "
            "Default: the current working directory.",
            exists=True,
            file_okay=False,
        ),
    ] = None,
    pdf: Annotated[
        Optional[Path],
        typer.Option(
            "--output",
            "-o",
            help="PDF output file path (when a single md input is used).",
        ),
    ] = None,
    css: Annotated[
        Optional[Path], typer.Option("--css", "-c", help="Input CSS file.", exists=True)
    ] = None,
    extras: Annotated[
        Optional[list[str]],
        typer.Option(
            "--extras",
            "-e",
            help="Extra markdown extension to activate (cam be used multiple times).",
        ),
    ] = None,
    config: Annotated[
        Optional[str],
        typer.Option(
            "--config",
            "-C",
            help="Markdown extensions configuration (as a JSON string).",
        ),
    ] = None,
    template: Annotated[
        bool,
        typer.Option(
            "--template",
            "-t",
            help="Enable Jinja template rendering (sandboxed). "
            "Never use with untrusted input.",
        ),
    ] = False,
    watch: Annotated[
        bool,
        typer.Option(
            "--watch", "-w", help="Automatically render PDF upon input file(s) changes."
        ),
    ] = False,
    workers: Annotated[
        int,
        typer.Option("--workers", "-W", help="Number of parallel workers to start."),
    ] = 4,
    version: Annotated[
        bool, typer.Option("--version", "-V", help="Display program version.")
    ] = False,
):
    """Markdown to PDF conversion tool with styles… and templates!"""
    if version:
        console.print(f"{metadata_version('md2pdf')}")
        raise typer.Exit()

    if md is None or not len(md):
        console.print("🤷‍♂️ No markdown input file. See `--help`")
        raise typer.Exit(code=2)

    if pdf is not None and len(md) > 1:
        console.print(
            "❌ PDF output option `[red]--output/-o[/red]`"
            " cannot be used with multiple input."
        )
        raise typer.Exit(code=2)

    if css is not None:
        console.print(f"💅 CSS file: [blue]{css}[/blue]")
        css = Path(css)

    if extras is not None:
        console.print(f"🔧 Extras: [blue]{extras}[/blue]")

    if template:
        console.print("⚠️  Template rendering enabled in a sandboxed environment")

    extras_config = None
    if config is not None:
        extras_config = parse_config(config)
        console.print(f"🔧 Configuration: [blue]{extras_config}[/blue]")

    # Pair each input with its own images folder (argument order matters)
    images: Optional[list[Optional[Path]]] = None
    if input_images:
        images = pair_input_images(ctx.meta.get(RAW_ARGS_META_KEY, []))
        images = (images + [None] * len(md))[: len(md)]

    # Run rendering and exit (if watch is not active)
    success = _start_threads(
        _get_progress(console),
        workers,
        md,
        pdf,
        css,
        extras,
        extras_config,
        template,
        images,
    )
    if not watch:
        raise typer.Exit(code=0 if success else 1)

    # Watch changes in CSS and markdown files
    paths_to_watch = ([css] if css else []) + md
    console.print(
        f"👀 Looking for changes in: {[str(p) for p in paths_to_watch]} "
        "(CTRL+C to quit)"
    )
    for changes in wf_watch(
        *paths_to_watch,
        force_polling=CLI_WATCH_FORCE_POOLING,
    ):
        changed_files = {Path(change[1]) for change in changes}
        console.rule(str(datetime.now()), align="right")
        console.print(f"⚡️ Detected changes in: {list(map(str, changed_files))}")
        changed_idx = [
            idx
            for idx, md_ in enumerate(md)
            if css in changed_files or md_ in changed_files
        ]
        changed_md = [md[idx] for idx in changed_idx]
        changed_images = [images[idx] for idx in changed_idx] if images else None

        _start_threads(
            _get_progress(console),
            workers,
            changed_md,
            pdf,
            css,
            extras,
            extras_config,
            template,
            changed_images,
        )

        watcher_callback()
