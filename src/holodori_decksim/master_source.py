"""Read an immutable android-database snapshot without changing the app's schema."""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen

DATABASE_REPOSITORY = "holodori-net/android-database"
CONTRACT_REPOSITORY = "holodori-net/android-protos"
CACHE = Path(__file__).resolve().parents[2] / ".local" / "master-source"


class PublicationVersionMismatch(ValueError):
    """The upstream manifest and completed report describe different revisions."""


def request_bytes(url: str) -> bytes:
    headers = {"User-Agent": "HolodoriDecks-sync", "Accept": "application/vnd.github+json"}
    token = os.getenv("GITHUB_TOKEN", "")
    if token and urlparse(url).hostname == "api.github.com":
        headers["Authorization"] = f"Bearer {token}"
    for attempt in range(3):
        try:
            with urlopen(Request(url, headers=headers), timeout=60) as response:
                return response.read()
        except OSError:
            if attempt == 2:
                raise
            time.sleep(attempt + 1)
    raise AssertionError("unreachable")


def read_source(repository: str, commit: str, path: str) -> bytes:
    if repository not in {DATABASE_REPOSITORY, CONTRACT_REPOSITORY}:
        raise ValueError(f"Unexpected master repository: {repository}")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Master sources must be pinned to a commit")
    if path.startswith("/") or ".." in path.split("/"):
        raise ValueError("Invalid source path")
    target = CACHE / repository / commit / path
    if target.exists():
        return target.read_bytes()
    data = request_bytes(f"https://raw.githubusercontent.com/{repository}/{commit}/{path}")
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".tmp")
    temporary.write_bytes(data)
    temporary.replace(target)
    return data


def source_path(filename: str) -> str:
    match = re.fullmatch(r"(Lang\w+)_(Kor|Eng|Jpn)\.json", filename)
    if match:
        return f"languages/{ {'Kor': 'kor', 'Eng': 'eng', 'Jpn': 'jpn'}[match[2]]}/{match[1]}.json"
    if not re.fullmatch(r"[A-Za-z0-9]+\.json", filename):
        raise ValueError(f"Invalid master table: {filename}")
    return f"tables/{filename}"


def snapshot_metadata(commit: str) -> tuple[dict, dict]:
    """Validate publication metadata before installing or fetching chart tooling."""
    manifest = json.loads(read_source(DATABASE_REPOSITORY, commit, "manifest.json"))
    report = json.loads(read_source(DATABASE_REPOSITORY, commit, "report.json"))
    if (manifest.get("schemaVersion") != 1 or report.get("schemaVersion") != 1
            or report.get("success") is not True or report.get("state") != "completed"):
        raise ValueError(f"Unsuccessful or unsupported Android master snapshot at {commit}")
    version = manifest.get("masterVersion", "")
    report_version = report.get("masterVersion", "")
    if any(not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value)
           for value in (version, report_version)):
        raise ValueError(f"Invalid Android master/report revision at {commit}")
    if report_version != version:
        raise PublicationVersionMismatch(
            f"Android master/report version mismatch at {commit}: "
            f"manifest={version}, report={report_version}. "
            "Upstream must publish matching metadata; existing data is retained.")
    validate_manifest(manifest)
    if set(manifest["languages"]) != set(report.get("languages", [])):
        raise ValueError("Android master/report locale mismatch")
    if report.get("app", {}).get("versionCode") != manifest["app"]["versionCode"]:
        raise ValueError("Android master/report app code mismatch")
    if any(report.get("outputs", {}).get(key) != manifest["databases"][key] for key in ("packs", "tables", "rows")):
        raise ValueError("Android master/report output counts mismatch")
    contract = report.get("inputs", {}).get("contractRevision", "")
    if not re.fullmatch(r"[0-9a-f]{40}", contract):
        raise ValueError("Android master is missing a valid contract revision")
    return manifest, report


def validate_manifest(manifest):
    if manifest.get("schemaVersion") != 1 or not re.fullmatch(r"[0-9a-f]{64}", manifest.get("masterVersion", "")):
        raise ValueError("Invalid Android master version")
    languages = manifest.get("languages", [])
    if (not isinstance(languages, list) or len(set(languages)) != len(languages)
            or not {"kor", "eng", "jpn"} <= set(languages)):
        raise ValueError("Android master is missing required locales")
    code = manifest.get("app", {}).get("versionCode")
    if type(code) is not int or code <= 0:
        raise ValueError("Invalid Android master app code")
    files = manifest.get("files", [])
    paths = [row.get("path", "") for row in files]
    if (not files or len(paths) != len(set(paths))
            or any(not re.fullmatch(r"(?:tables|languages/[a-z]+)/[A-Za-z0-9]+\.json", path) for path in paths)
            or any(type(row.get("rows")) is not int or row["rows"] < 0 for row in files)):
        raise ValueError("Invalid or duplicate Android manifest files")
    counts = {"packs": len(files), "tables": len(files), "rows": sum(row["rows"] for row in files)}
    if any(manifest.get("databases", {}).get(k) != v for k, v in counts.items()):
        raise ValueError("Android manifest output counts mismatch")


class AndroidMaster:
    def __init__(self, commit: str, *, publication=None):
        from google.protobuf import descriptor_pool, message_factory
        from google.protobuf.descriptor_pb2 import FileDescriptorSet

        self.commit = commit
        self._mirror_files = None
        if publication is None:
            self.manifest, self.report = snapshot_metadata(commit)
            self.contract_commit = self.report["inputs"]["contractRevision"]
        else:
            from .master_mirror import replay
            self.manifest, self._mirror_files = replay(commit, publication)
            self.report = None
            self.contract_commit = publication["contract_commit"]
        self.version = self.manifest["masterVersion"]
        self.files = {row["path"]: row for row in self.manifest["files"]}
        descriptor_bytes = read_source(CONTRACT_REPOSITORY, self.contract_commit, "descriptor-set.pb")
        self.contract_sha256 = hashlib.sha256(descriptor_bytes).hexdigest()
        contract = json.loads(read_source(CONTRACT_REPOSITORY, self.contract_commit, "report.json"))
        if (contract.get("schemaVersion") != 1
                or contract.get("app", {}).get("versionCode") != self.manifest["app"]["versionCode"]
                or contract.get("artifacts", {}).get("descriptorSet", {}).get("sha256") != self.contract_sha256):
            raise ValueError("Android descriptor digest/app contract mismatch")
        descriptors = FileDescriptorSet.FromString(descriptor_bytes)
        pool = descriptor_pool.DescriptorPool()
        pending = {file.name: file for file in descriptors.file}
        added = set()
        while pending:
            ready = [file for file in pending.values() if set(file.dependency) <= added]
            if not ready:
                raise ValueError("Unresolved Android descriptor dependencies")
            for file in ready:
                pool.Add(file)
                added.add(file.name)
                del pending[file.name]
        self.options = message_factory.GetMessageClass(pool.FindMessageTypeByName("google.protobuf.FieldOptions"))
        self.extensions = {name: pool.FindExtensionByName("options.master." + name) for name in ("pk", "fk", "optional")}
        self.rows = {}
        self.messages = {}
        self.enums = {}

        def collect_enum(enum, prefix):
            self.enums[f"{prefix}.{enum.name}"] = (enum.name, {v.number: v.name for v in enum.value})

        def collect(message, prefix):
            name = f"{prefix}.{message.name}"
            self.messages[name] = message
            for enum in message.enum_type:
                collect_enum(enum, name)
            for child in message.nested_type:
                collect(child, name)

        for file in descriptors.file:
            for enum in file.enum_type:
                collect_enum(enum, f".{file.package}")
            for message in file.message_type:
                collect(message, f".{file.package}")

    def _field(self, value, field):
        if field.type == field.TYPE_ENUM:
            enum_name, values = self.enums[field.type_name]
            if (not isinstance(value, dict) or set(value) != {"name", "number"}
                    or type(value.get("number")) is not int or values.get(value["number"]) != value["name"]):
                raise ValueError(f"Unknown/inconsistent enum: {field.type_name}={value!r}")
            return f"{enum_name}_{value['name']}"
        if field.type == field.TYPE_MESSAGE:
            return self._message(value, field.type_name)
        integers = {field.TYPE_INT32: (32, False), field.TYPE_SINT32: (32, False),
                    field.TYPE_SFIXED32: (32, False), field.TYPE_UINT32: (32, True), field.TYPE_FIXED32: (32, True),
                    field.TYPE_INT64: (64, False), field.TYPE_SINT64: (64, False),
                    field.TYPE_SFIXED64: (64, False), field.TYPE_UINT64: (64, True), field.TYPE_FIXED64: (64, True)}
        valid = False
        if field.type in integers:
            bits, unsigned = integers[field.type]
            valid = (isinstance(value, str) and bool(re.fullmatch(r"-?\d+", value))) if bits == 64 else type(value) is int
            if valid:
                valid = (0 if unsigned else -(2 ** (bits - 1))) <= int(value) < 2 ** (bits if unsigned else bits - 1)
        elif field.type in (field.TYPE_STRING, field.TYPE_BYTES):
            valid = isinstance(value, str)
        elif field.type == field.TYPE_BOOL:
            valid = type(value) is bool
        elif field.type in (field.TYPE_FLOAT, field.TYPE_DOUBLE):
            valid = type(value) in (int, float) and math.isfinite(value)
        if not valid:
            raise ValueError(f"Invalid scalar {field.name} (protobuf type {field.type}): {value!r}")
        # Preserve int64 strings so JavaScript never loses integer precision.
        return value

    def _message(self, row, message_name):
        if not isinstance(row, dict):
            raise ValueError(f"Expected object: {message_name}")
        fields = {f.name: f for f in self.messages[message_name].field}
        result = {}
        for name, value in row.items():
            if name not in fields:
                raise ValueError(f"Unknown Android field: {message_name}.{name}")
            field = fields[name]
            if field.type == field.TYPE_MESSAGE and self.messages[field.type_name].options.map_entry:
                if not isinstance(value, dict):
                    raise ValueError(f"Expected map: {message_name}.{name}")
                value_field = self.messages[field.type_name].field[1]
                converted = {k: self._field(v, value_field) for k, v in value.items()}
            elif field.label == field.LABEL_REPEATED:
                if not isinstance(value, list):
                    raise ValueError(f"Expected array: {message_name}.{name}")
                converted = [self._field(item, field) for item in value]
            else:
                converted = self._field(value, field)
            camel = field.json_name or re.sub(r"_([a-z])", lambda m: m[1].upper(), name)
            result[camel] = converted
        return result

    def _option(self, field, name):
        return self.options.FromString(field.options.SerializeToString()).Extensions[self.extensions[name]]

    @staticmethod
    def _key(value):
        return value["number"] if isinstance(value, dict) else value

    def validate_references(self, filenames):
        """Check consumed inputs against declared FK targets, without traversing unrelated graphs."""
        filenames = tuple(filenames)
        def missing(names):
            return sorted(name for name in set(names) if source_path(name) not in self.rows)
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(self.table, missing(filenames)))
        targets = set()
        for filename in filenames:
            path = source_path(filename)
            if path.startswith("tables/"):
                for field in self.messages[f".entity.master.{Path(path).stem}"].field:
                    if reference := self._option(field, "fk"):
                        name = reference.split(":")[0]
                        targets.add(f"{name}_Kor.json" if name.startswith("Lang") else f"{name}.json")
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(self.table, missing(targets)))
        columns = {}
        for filename in filenames:
            path = source_path(filename)
            if path.startswith("languages/"):
                continue
            for field in self.messages[f".entity.master.{Path(path).stem}"].field:
                reference = self._option(field, "fk")
                if not reference:
                    continue
                table, column = reference.split(":")
                target = f"{table}_Kor.json" if table.startswith("Lang") else f"{table}.json"
                if reference not in columns:
                    target_path = source_path(target)
                    columns[reference] = {self._key(row.get(column, "")) for row in self.rows[target_path]}
                for row in self.rows[path]:
                    value = row.get(field.name)
                    values = value if isinstance(value, list) else [value]
                    optional = self._option(field, "optional")
                    if not values and not optional:
                        raise ValueError(f"Missing required Master reference: {path}.{field.name}")
                    for item in values:
                        item = self._key(item)
                        if item in (None, "", 0) and item not in columns[reference]:
                            if optional:
                                continue
                            raise ValueError(f"Missing required Master reference: {path}.{field.name}")
                        if item not in columns[reference]:
                            raise ValueError(f"Dangling Master reference: {path}.{field.name}={item!r} -> {reference}")

    def export_build_inputs(self, root: Path) -> None:
        """Hand only checked bytes to Node. Keep the source outside public artifacts."""
        languages = (
            "LangCard",
            "LangCharacter",
            "LangCharacterGrouping",
            "LangCondition",
            "LangGeneratedLiveActiveSkillEffect",
            "LangGeneratedLiveActiveSkillLevel",
            "LangGeneratedLiveLeaderSkill",
            "LangGeneratedLivePassiveSkillEffect",
            "LangGeneratedLivePassiveSkillLevel",
            "LangGeneratedLiveSkillEffectTarget",
            "LangGeneratedLiveSkillTrigger",
            "LangGeneratedLiveSpecialSkillLevel",
            "LangGeneratedSkillTreeConnectEffect",
            "LangGeneratedSkillTreeEffect",
            "LangGeneratedSkillTreeEffectPassiveTrigger",
            "LangGeneratedSkillTreeEffectTarget",
            "LangItem",
            "LangMusic",
            "LangSkillTreeEffect",
            "LangSkillTreePoint",
        )
        names = [f"{table}_{suffix}.json" for table in languages for suffix in ("Eng", "Jpn", "Kor")]
        names.extend(["Card.json", "LiveCombo.json", "LiveNote.json",
                      "MusicDifficulty.json", "MusicDifficultyChart.json"])
        files = {"manifest.json": json.dumps(self.manifest).encode()}
        for name in names:
            path = source_path(name)
            _, expected = self.table(name)
            raw = (self._mirror_files[path] if self._mirror_files is not None
                   else read_source(DATABASE_REPOSITORY, self.commit, path))
            if hashlib.sha256(raw).hexdigest() != expected:
                raise ValueError(f"Build input changed during validation: {name}")
            files[path] = raw
        base = root / self.commit
        base.mkdir(parents=True, exist_ok=True)
        hashes = {}
        for path, raw in files.items():
            target = base / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
            hashes[path] = hashlib.sha256(raw).hexdigest()
        (base / "hashes.json").write_text(json.dumps(hashes, sort_keys=True), encoding="utf-8")

    def table(self, filename: str) -> tuple[str, str]:
        path = source_path(filename)
        if path not in self.files:
            raise ValueError(f"Required table absent from manifest: {path}")
        raw = (self._mirror_files[path] if self._mirror_files is not None
               else read_source(DATABASE_REPOSITORY, self.commit, path))
        rows = json.loads(raw)
        if not isinstance(rows, list) or len(rows) != self.files[path]["rows"]:
            raise ValueError(f"Android table row count mismatch: {path}")
        table_name = Path(path).stem
        keys = ["id"] if path.startswith("languages/") else [
            field.name for field in self.messages[f".entity.master.{table_name}"].field if self._option(field, "pk")]
        defaults = {"id": ""} if path.startswith("languages/") else {
            field.name: "" if field.type in (field.TYPE_STRING, field.TYPE_BYTES) else 0
            for field in self.messages[f".entity.master.{table_name}"].field}
        seen = set()
        wrapped = []
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError(f"Invalid Master row: {path}")
            key = tuple(self._key(row.get(name, defaults[name])) for name in keys)
            if keys and ("" in key or key in seen):
                raise ValueError(f"Missing/duplicate primary key: {path} {keys}={key}")
            seen.add(key)
            if path.startswith("languages/"):
                if "id" not in row or set(row) - {"id", "text"} or not all(isinstance(v, str) for v in row.values()):
                    raise ValueError(f"Invalid language row: {path}")
                data = dict(row)
            else:
                data = self._message(row, f".entity.master.{table_name}")
            # Existing normalizers also read primary keys from the outer envelope.
            outer = {key: value["number"] if isinstance(value, dict) and set(value) == {"name", "number"}
                     else value for key, value in row.items() if not isinstance(value, (list, dict))
                     or (isinstance(value, dict) and set(value) == {"name", "number"})}
            wrapped.append({**outer, "data": data})
        self.rows[path] = rows
        return json.dumps(wrapped, ensure_ascii=False), hashlib.sha256(raw).hexdigest()
