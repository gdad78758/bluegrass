#!/usr/bin/env python3
"""Generate a combined ChordPro set list from numbered files in the current folder."""

from __future__ import annotations

import argparse
from difflib import SequenceMatcher
import random
import re
from datetime import date, timedelta
from pathlib import Path


DEFAULT_OUTPUT = "Finished Set List.chopro"
DEFAULT_LIST = Path("notes") / "set_list" / "setlist.txt"
NUMBER_PREFIX = re.compile(r"^(\d{2})(?!\d)")
MULTISPACE_OR_DASH = re.compile(r"[\s-]+")
FUZZY_MATCH_CUTOFF = 0.72
VERBOSE_MATCH_CUTOFF = 0.5
MAX_VERBOSE_MATCHES = 3


def find_input_files(folder: Path, output_name: str) -> list[Path]:
    output_path = (folder / output_name).resolve()
    default_output_path = (folder / DEFAULT_OUTPUT).resolve()
    candidates: list[tuple[int, str, Path]] = []

    for path in folder.iterdir():
        if not path.is_file():
            continue
        if path.suffix.lower() != ".chopro":
            continue
        match = NUMBER_PREFIX.match(path.name)
        if not match:
            continue
        resolved = path.resolve()
        if resolved in {output_path, default_output_path}:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if text.count("{new_song}") > 1:
            continue
        number = int(match.group(1))
        candidates.append((number, path.name.lower(), path))

    candidates.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in candidates]


def build_set_list(files: list[Path]) -> str:
    chunks: list[str] = []
    for path in files:
        text = path.read_text(encoding="utf-8", errors="replace")
        if text and not text.endswith("\n"):
            text += "\n"
        stripped = text.lstrip("\ufeff \t\r\n")
        if stripped.startswith("{new_song}"):
            chunks.append(text)
        else:
            chunks.append("{new_song}\n" + text)
    return "".join(chunks)


def normalize_title(title: str) -> str:
    """Normalize punctuation and spacing before comparing song titles."""
    return re.sub(r"\W+", " ", title.casefold()).strip()


def find_files_from_list(
    list_path: Path, set_list_folder: Path, verbose: bool = False
) -> list[Path]:
    """Return ordered .chopro files based on titles listed in list_path."""
    # Build a recursive index once so titles can resolve to files in subfolders.
    chopro_index: dict[str, Path] = {}
    for path in sorted(set_list_folder.rglob("*.chopro"), key=lambda p: str(p).lower()):
        key = path.stem.casefold()
        chopro_index.setdefault(key, path)

    candidates = list(chopro_index.items())
    files: list[Path] = []
    for line in list_path.read_text(encoding="utf-8", errors="replace").splitlines():
        title = line.strip()
        if not title:
            continue
        chopro = chopro_index.get(title.casefold())
        if chopro:
            files.append(chopro)
            if verbose:
                print(f"{title!r}: possible matches:")
                print(f"  {chopro} (exact match, similarity: 100%) [selected]")
            continue

        normalized_title = normalize_title(title)
        matches = (
            sorted(
                (
                    (
                        SequenceMatcher(
                            None, normalized_title, normalize_title(candidate_title)
                        ).ratio(),
                        candidate_path,
                    )
                    for candidate_title, candidate_path in candidates
                ),
                key=lambda match: (-match[0], str(match[1]).casefold()),
            )
            if normalized_title
            else []
        )
        best_score, best_path = matches[0] if matches else (0.0, None)
        if best_path is not None and best_score >= FUZZY_MATCH_CUTOFF:
            files.append(best_path)

        if verbose:
            possible_matches = [
                (score, path)
                for score, path in matches
                if score >= VERBOSE_MATCH_CUTOFF
            ][:MAX_VERBOSE_MATCHES]
            if not possible_matches:
                print(f"{title!r}: no possible matches found")
                continue
            print(f"{title!r}: possible matches:")
            for score, path in possible_matches:
                selected = path == best_path and best_score >= FUZZY_MATCH_CUTOFF
                marker = " [selected]" if selected else ""
                print(f"  {path} (similarity: {score:.0%}){marker}")
            if best_score < FUZZY_MATCH_CUTOFF:
                print(
                    "  No match selected "
                    f"(best similarity is below {FUZZY_MATCH_CUTOFF:.0%})."
                )
    return files


def find_random_files(folders: list[Path], count: int) -> list[Path]:
    candidates: list[Path] = []
    for folder in folders:
        if not folder.is_dir():
            continue
        for path in folder.iterdir():
            if not path.is_file():
                continue
            if path.name.startswith("00"):
                continue
            if path.stem.lower() in {"random", "working songs", "finished set list"}:
                continue
            if path.suffix.lower() == ".chopro":
                candidates.append(path)
    if len(candidates) < count:
        return []
    return random.sample(candidates, count)


def song_slug(stem: str) -> str:
    """Convert a display title to the slug format used in song query strings."""
    normalized = re.sub(r"\s*-\s*", "-", stem.strip())
    return MULTISPACE_OR_DASH.sub("-", normalized)


def song_list_href(path: Path) -> str:
    parent = path.parent.name.casefold()
    if parent == "christmas":
        return "Christmas.html"
    return "notes/set_list/songs.html"


H2_DATE = re.compile(r"<h2>(\d{4}-\d{2}-\d{2})</h2>")


def next_sunday_after(d: date) -> date:
    """Return the Sunday that immediately follows d (never d itself)."""
    days_until_sunday = (6 - d.weekday()) % 7 or 7  # weekday: Mon=0 … Sun=6
    return d + timedelta(days=days_until_sunday)


def log_random_selection(log_path: Path, files: list[Path]) -> None:
    existing = ""
    if log_path.is_file():
        existing = log_path.read_text(encoding="utf-8", errors="replace")

    today = date.today()
    m = H2_DATE.search(existing)
    if m:
        candidate = next_sunday_after(date.fromisoformat(m.group(1)))
    else:
        candidate = None
    if candidate is None or candidate <= today:
        candidate = next_sunday_after(today)
    stamp = candidate.isoformat()
    lines = [f"<h2>{stamp}</h2>"]
    for path in files:
        title = path.stem
        slug = song_slug(title)
        href = song_list_href(path)
        lines.append(f"<a href={href}?cb={stamp}&song={slug}>{title}</a> <br>")

    block = "\n".join(lines) + "\n"
    # Insert after <body> if present, otherwise prepend to the whole file.
    body_tag = "<body>"
    if body_tag in existing:
        idx = existing.index(body_tag) + len(body_tag)
        output = existing[:idx] + "\n" + block + existing[idx:]
    else:
        output = block + existing
    log_path.write_text(output, encoding="utf-8")


def write_song_list(output_path: Path, files: list[Path]) -> None:
    list_path = output_path.with_suffix(".html")
    titles = [path.stem for path in files]
    title = output_path.stem
    items = "\n".join(f"    <li>{name}</li>" for name in titles)
    html = (
        "<!doctype html>\n"
        "<html lang=\"en\">\n"
        "  <head>\n"
        "    <meta charset=\"utf-8\">\n"
        f"    <title>{title}</title>\n"
        "  </head>\n"
        "  <body>\n"
        f"    <h1>{title}</h1>\n"
        "    <ul>\n"
        f"{items}\n"
        "    </ul>\n"
        "  </body>\n"
        "</html>\n"
    )
    list_path.write_text(html, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Concatenate numbered .chopro files in the current folder into a set list."
        )
    )
    parser.add_argument(
        "-o",
        "--output",
        default=DEFAULT_OUTPUT,
        help=f"Output file name (default: {DEFAULT_OUTPUT})",
    )
    parser.add_argument(
        "--random",
        action="store_true",
        help="Select 7 random songs: 2 from Christmas, 5 from notes/set_list",
    )
    parser.add_argument(
        "--list",
        default=None,
        metavar="FILE",
        help=(
            f"Text file with song titles (one per line) in desired order "
            f"(default when present: {DEFAULT_LIST})"
        ),
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="List possible .chopro matches for each title in the list file",
    )
    args = parser.parse_args()

    folder = Path.cwd()

    # Determine list file path
    if args.list:
        list_path: Path | None = Path(args.list)
    elif (folder / DEFAULT_LIST).is_file():
        list_path = folder / DEFAULT_LIST
    else:
        list_path = None

    if list_path and not args.random:
        if not list_path.is_absolute():
            list_path = folder / list_path
        files = find_files_from_list(list_path, list_path.parent, args.verbose)
        if not files:
            print(f"No matching .chopro files found for titles in {list_path}.")
            return 1
    elif args.random:
        christmas_files = find_random_files([folder / "Christmas"], 2)
        set_list_files = find_random_files([folder / "notes" / "set_list" / "Finished"], 5)
        if not christmas_files or not set_list_files:
            print("Not enough .chopro files found for random selection.")
            return 1
        files = christmas_files + set_list_files
        log_random_selection(folder / "random_log.html", files)
    else:
        files = find_input_files(folder, args.output)
    if not files:
        print("No matching .chopro files found.")
        return 1

    output_path = folder / args.output
    content = build_set_list(files)
    output_path.write_text(content, encoding="utf-8")
    write_song_list(output_path, files)
    print(f"Wrote {output_path.name} with {len(files)} songs.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
