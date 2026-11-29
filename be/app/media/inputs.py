"""M49: what ffmpeg and ffprobe read: a local file, or a stored file in R2 as a presigned
GET URL (`LocalStorage.media_input`). Pure helpers, no I/O but reading a concat list.

ffmpeg reads http(s) inputs itself, so nothing is downloaded first. For every URL input
the arguments get http reconnect options (a dropped connection is resumed), and a concat
list that names URLs gets a protocol whitelist (the concat demuxer only opens local files
by default). Arguments without a URL are returned unchanged: local work runs exactly the
same commands as before.
"""

from collections.abc import Callable
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

# A stored file: its local path, or a presigned URL of its object.
type MediaInput = Path | str

NETWORK_INPUT_OPTIONS = ("-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "5")
CONCAT_PROTOCOL_WHITELIST = ("-protocol_whitelist", "file,http,https,tcp,tls,crypto")
_URL_PREFIXES = ("http://", "https://")


def is_url(value: object) -> bool:
    return isinstance(value, str) and value.startswith(_URL_PREFIXES)


def input_suffix(media_input: MediaInput) -> str:
    """`.mp3` for `/a/v1.mp3` and for `https://host/bucket/media/a/v1.mp3?X-Amz-...`."""
    if isinstance(media_input, Path):
        return media_input.suffix
    if is_url(media_input):
        return PurePosixPath(urlsplit(media_input).path).suffix
    return PurePosixPath(media_input).suffix


def input_name(media_input: MediaInput) -> str:
    """The file name of a local path or of a URL's object (no query)."""
    if isinstance(media_input, Path):
        return media_input.name
    if is_url(media_input):
        return PurePosixPath(urlsplit(media_input).path).name
    return PurePosixPath(media_input).name


def concat_list_names_url(text: str) -> bool:
    """Whether a concat demuxer list (`file '...'` lines) names an http(s) input."""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("file "):
            value = stripped[5:].strip().strip("'\"")
            if is_url(value):
                return True
    return False


def network_arguments(
    arguments: list[str], *, read_text: Callable[[str], str | None] | None = None
) -> list[str]:
    """`arguments` with the network options before every URL input (`-i URL`, or a bare
    URL such as ffprobe's input), and the protocol whitelist before a concat list that
    names URLs (`-f concat ... -i list.txt`). Unchanged when nothing is remote."""
    result: list[str] = []
    index = 0
    is_concat_next = False
    while index < len(arguments):
        argument = arguments[index]
        if argument == "-f" and index + 1 < len(arguments):
            is_concat_next = arguments[index + 1] == "concat"
        if argument == "-i" and index + 1 < len(arguments):
            target = arguments[index + 1]
            if is_url(target):
                result.extend(NETWORK_INPUT_OPTIONS)
            elif is_concat_next and read_text is not None:
                text = read_text(target)
                if text is not None and concat_list_names_url(text):
                    result.extend(CONCAT_PROTOCOL_WHITELIST)
            result.extend((argument, target))
            is_concat_next = False
            index += 2
            continue
        if is_url(argument) and (index == 0 or arguments[index - 1] != "-i"):
            result.extend(NETWORK_INPUT_OPTIONS)
        result.append(argument)
        index += 1
    return result


def read_small_text(path: str) -> str | None:
    """A concat list's text (at most 1 MiB), or None when it cannot be read."""
    try:
        with open(path, encoding="utf-8", errors="replace") as file:
            return file.read(1024 * 1024)
    except OSError:
        return None
