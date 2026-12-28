"""Skills: folders of instructions the agent can load when a task needs them.

The format is described at https://agentskills.io/specification.
Each skill is a folder with a SKILL.md: a short header (name, description), then
instructions. Only the header goes in the system prompt until the skill is loaded.
"""
import re
from pathlib import Path

MAX_CHARS = 20_000  # longest text returned from one file, about 5,000 tokens


def parse(text):
    """Split SKILL.md into (header dict, instructions).

    Reads the simple subset of YAML that skills use: `key: value` lines, quoted
    values, values continued on indented lines, and `metadata`, which is returned as
    a dict. Other nested values aren't supported.
    """
    lines = text.lstrip("\ufeff").splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("must start with a --- header")
    try:
        end = next(i for i, line in enumerate(lines[1:], 1) if line.strip() == "---")
    except StopIteration:
        raise ValueError("the header has no closing ---") from None

    def unquote(value):
        quoted = len(value) > 1 and value[0] == value[-1] and value[0] in "\"'"
        return value[1:-1] if quoted else value

    header, key, metadata = {}, None, {}
    for line in lines[1:end]:
        if key == "metadata" and line[:1] in (" ", "\t"):
            name, _, value = line.partition(":")
            metadata[name.strip()] = unquote(value.strip())
        elif key and line[:1] in (" ", "\t"):
            header[key] = (header[key] + " " + line.strip()).strip()
        elif ":" in line and not line.startswith("#"):
            key, _, value = line.partition(":")
            key, value = key.strip(), value.strip()
            header[key] = "" if re.fullmatch(r"[|>][+-]?", value) else value
    header = {key: unquote(value) for key, value in header.items()}
    header["metadata"] = metadata
    return header, "\n".join(lines[end + 1:]).strip()


def clip(text):
    if len(text) <= MAX_CHARS:
        return text
    return text[:MAX_CHARS] + f"\n[cut off: only the first {MAX_CHARS} characters are shown]"


class Skill:
    def __init__(self, folder):
        self.folder = Path(folder).resolve()
        header, _ = parse((self.folder / "SKILL.md").read_text(encoding="utf-8"))
        self.name, self.description = header.get("name", ""), header.get("description", "")
        self.needs_tool = header["metadata"].get("needs-tool", "")  # an MCP tool it can't work without
        if not re.fullmatch(r"[a-z0-9-]{1,64}", self.name):
            raise ValueError("name must be 1-64 lowercase letters, digits or hyphens")
        if not self.description:
            raise ValueError("description is missing")

    def instructions(self):
        """The full text given to the model, ending with a list of any extra files."""
        _, body = parse((self.folder / "SKILL.md").read_text(encoding="utf-8"))
        text = f"Instructions for the skill {self.name}:\n\n{clip(body)}"
        files = sorted(str(p.relative_to(self.folder)) for p in self.folder.rglob("*")
                       if p.is_file() and p.name != "SKILL.md")
        if files:
            text += "\n\nFiles you can read with read_skill_file: " + ", ".join(files)
        return text

    def read(self, path):
        """Read an extra file. Refuses anything outside the skill's folder."""
        target = (self.folder / path).resolve()
        if not target.is_relative_to(self.folder):
            raise ValueError("path is outside the skill's folder")
        return clip(target.read_text(encoding="utf-8"))


def discover(folder):
    """Find skills in a folder. Returns ({name: Skill}, [problems])."""
    found, problems = {}, []
    for path in sorted(Path(folder).glob("*/SKILL.md")):
        try:
            skill = Skill(path.parent)
            if skill.name in found:
                raise ValueError(f"another skill is already named {skill.name}")
            found[skill.name] = skill
        except (OSError, ValueError) as e:
            problems.append(f"{path}: {e}")
    return found, problems
