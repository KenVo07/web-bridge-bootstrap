
class GitAdapter:
    def __init__(self, root: Path, environment_allowlist: Sequence[str] = ("PATH", "HOME", "LANG")):
        self.root = root.resolve(strict=True)
        self.environment_allowlist = environment_allowlist
        self._run(["rev-parse", "--is-inside-work-tree"])

    def _run(self, args: Sequence[str], *, timeout: int = 120, check: bool = True) -> subprocess.CompletedProcess[str]:
        proc = subprocess.run(
            ["git", "-C", str(self.root), *args],
            shell=False,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            env=sanitized_environment(self.environment_allowlist),
        )
        if check and proc.returncode != 0:
            raise StateError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
        return proc

    def branch(self) -> str:
        return self._run(["branch", "--show-current"]).stdout.strip()

    def head(self) -> str:
        return self._run(["rev-parse", "HEAD"]).stdout.strip()

    def tree(self) -> str:
        return self._run(["rev-parse", "HEAD^{tree}"]).stdout.strip()

    def status(self) -> dict[str, Any]:
        porcelain = self._run(["status", "--porcelain=v1", "--untracked-files=all"]).stdout
        return {
            "branch": self.branch(),
            "head": self.head(),
            "tree": self.tree(),
            "clean": not bool(porcelain.strip()),
            "porcelain": porcelain.splitlines(),
        }

    def diff(self, staged: bool = False) -> str:
        args = ["diff", "--no-ext-diff", "--binary"]
        if staged:
            args.append("--cached")
        return self._run(args).stdout

    def assert_checkpoint_branch(self, checkpoint_branch: str, protected: Sequence[str]) -> None:
        branch = self.branch()
        if branch in set(protected):
            raise SecurityError(f"protected branch mutation forbidden: {branch}")
        if branch != checkpoint_branch:
            raise SecurityError(f"mutation requires checkpoint branch {checkpoint_branch}, current={branch}")

    def checkpoint(self, checkpoint_branch: str, protected: Sequence[str], paths: Sequence[str], message: str) -> dict[str, Any]:
        self.assert_checkpoint_branch(checkpoint_branch, protected)
        if not isinstance(message, str) or not message.strip() or len(message) > 240:
            raise ContractError("checkpoint message must be 1..240 characters")
        if not paths:
            raise ContractError("checkpoint paths must be non-empty")
        safe_paths: list[str] = []
        for raw in paths:
            target = resolve_contained(self.root, raw, must_exist=False)
            safe_paths.append(str(target.relative_to(self.root)))
        self._run(["add", "--", *safe_paths])
        if self._run(["diff", "--cached", "--quiet"], check=False).returncode == 0:
            raise StateError("checkpoint has no staged changes")
        self._run(["commit", "-m", message])
        return self.status()

    def source_manifest(self, tracked_only: bool = True) -> dict[str, Any]:
        if tracked_only:
            output = self._run(["ls-files", "-z"]).stdout
            rels = [x for x in output.split("\x00") if x]
        else:
            rels = [str(p.relative_to(self.root)) for p in self.root.rglob("*") if p.is_file() and ".git" not in p.parts]
        files: list[dict[str, Any]] = []
        for rel in sorted(rels):
            raw = self.root / rel
            if raw.is_symlink():
                raise SecurityError(f"tracked symlink forbidden: {rel}")
            path = resolve_contained(self.root, rel, must_exist=True)
            if path.is_file():
                files.append({"path": rel.replace(os.sep, "/"), "sha256": sha256_file(path), "size": path.stat().st_size})
        manifest = {
            "schema": "web-bridge-source-manifest/v1",
            "generated_at": utcnow(),
            "git_head": self.head(),
            "git_tree": self.tree(),
            "files": files,
        }
        manifest["manifest_sha256"] = sha256_bytes(canonical_json(manifest).encode("utf-8"))
        return manifest


def safe_zip_members(archive: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    members = archive.infolist()
    seen: set[str] = set()
    for info in members:
        name = info.filename.replace("\\", "/")
        pure = Path(name)
        if name.startswith("/") or pure.is_absolute() or ".." in pure.parts or "\x00" in name:
            raise SecurityError(f"unsafe ZIP member: {name}")
        if name in seen:
            raise SecurityError(f"duplicate ZIP member: {name}")
        seen.add(name)
        unix_mode = (info.external_attr >> 16) & 0o170000
        if unix_mode == 0o120000:
            raise SecurityError(f"ZIP symlink forbidden: {name}")
    return members


def deterministic_zip(entries: Mapping[str, bytes], output: Path) -> dict[str, Any]:
    output.parent.mkdir(parents=True, exist_ok=True)
    manifest_files: list[dict[str, Any]] = []
    normalized: dict[str, bytes] = {}
    for name, data in entries.items():
        name = name.replace("\\", "/")
        if name.startswith("/") or ".." in Path(name).parts or not name:
            raise SecurityError(f"unsafe package path: {name}")
        if name in normalized:
            raise StateError(f"duplicate package path: {name}")
        normalized[name] = data
        manifest_files.append({"path": name, "sha256": sha256_bytes(data), "size": len(data)})
    manifest = {
        "schema": "web-bridge-package-manifest/v1",
        "files": sorted(manifest_files, key=lambda x: x["path"]),
    }
    manifest_bytes = (canonical_json(manifest) + "\n").encode("utf-8")
    normalized["MANIFEST.json"] = manifest_bytes
    fd, tmp_name = tempfile.mkstemp(prefix=f".{output.name}.", dir=output.parent)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
            for name in sorted(normalized):
                info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                archive.writestr(info, normalized[name])
        os.replace(tmp, output)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            tmp.unlink()
        raise
    return {
        "path": str(output),
        "sha256": sha256_file(output),
        "manifest_sha256": sha256_bytes(manifest_bytes),
        "entries": len(normalized),
    }


def verify_deterministic_package(path: Path) -> dict[str, Any]:
    with zipfile.ZipFile(path, "r") as archive:
        members = safe_zip_members(archive)
        names = {i.filename for i in members}
        if "MANIFEST.json" not in names:
            raise StateError("package manifest missing")
        manifest = strict_json_loads(archive.read("MANIFEST.json").decode("utf-8"))
        for item in manifest.get("files", []):
            data = archive.read(item["path"])
            if sha256_bytes(data) != item["sha256"] or len(data) != item["size"]:
                raise StateError(f"package member mismatch: {item['path']}")
        return {"sha256": sha256_file(path), "members": len(members), "verified": True}


class PackageBuilder:
    def __init__(self, config: BridgeConfig, store: Store, artifacts: ArtifactStore):
        self.config = config
        self.store = store
        self.artifacts = artifacts

    def build_state_package(self, project_id: str, output: Path) -> dict[str, Any]:
        project = self.store.project(project_id)
        with tempfile.TemporaryDirectory(prefix="web-bridge-state-") as td:
            backup_path = Path(td) / "bridge.sqlite3"
            target = sqlite3.connect(backup_path)
            try:
                self.store.connection.backup(target)
                target.execute("PRAGMA integrity_check")
            finally:
                target.close()
            entries: dict[str, bytes] = {
                "state/bridge.sqlite3": backup_path.read_bytes(),
                "state/metadata.json": (canonical_json({
                    "schema": "web-bridge-state-package/v1",
                    "project_id": project_id,
                    "project_root": project["root"],
                    "created_at": utcnow(),
                }) + "\n").encode("utf-8"),
            }
            for prefix in sorted(self.config.artifact_dir.iterdir()) if self.config.artifact_dir.exists() else []:
                if not prefix.is_dir():
                    continue
                for item in sorted(prefix.iterdir()):
                    if item.is_file():
                        digest = prefix.name + item.name
                        if HEX64_RE.fullmatch(digest):
                            data = item.read_bytes()
                            if sha256_bytes(data) != digest:
                                raise StateError(f"corrupt artifact blocks package: {digest}")
                            entries[f"artifacts/{digest}"] = data
            report = deterministic_zip(entries, output)
            digest = self.artifacts.put_bytes(output.read_bytes())
            package_id = self.store.record_package(project_id, "StatePackage", digest, report["manifest_sha256"], None)
            return {**report, "artifact_digest": digest, "package_id": package_id}

    def restore_state_package(self, package: Path, destination: Path) -> dict[str, Any]:
        destination.mkdir(parents=True, exist_ok=True)
        if any(destination.iterdir()):
            raise StateError("restore destination must be empty")
        verify_deterministic_package(package)
        with zipfile.ZipFile(package, "r") as archive:
            members = safe_zip_members(archive)
            for info in members:
                if info.filename == "MANIFEST.json":
                    continue
                target = resolve_contained(destination, info.filename, must_exist=False)
                target.parent.mkdir(parents=True, exist_ok=True)
                atomic_write(target, archive.read(info.filename))
        db = destination / "state/bridge.sqlite3"
        conn = sqlite3.connect(db)
        try:
            result = conn.execute("PRAGMA integrity_check").fetchone()[0]
            if result != "ok":
                raise StateError(f"restored SQLite integrity check: {result}")
        finally:
            conn.close()
        return {"restored": True, "destination": str(destination), "members": len(members)}

    def build_prebuilt_package(self, project_id: str, source_root: Path, output: Path) -> dict[str, Any]:
        project = self.store.project(project_id)
        source_root = resolve_contained(Path(project["root"]), source_root, must_exist=True)
        entries: dict[str, bytes] = {}
        for path in sorted(source_root.rglob("*")):
            if ".git" in path.parts or "__pycache__" in path.parts or path.name.endswith((".pyc", ".pyo")):
                continue
            if path.is_symlink():
                raise SecurityError(f"source symlink forbidden: {path}")
            if path.is_file():
                rel = path.relative_to(source_root).as_posix()
                entries[f"source/{rel}"] = path.read_bytes()
        git = GitAdapter(Path(project["root"]), self.config.environment_allowlist)
        source_manifest = git.source_manifest(tracked_only=True)
        entries["PREBUILT_PACKAGE.json"] = (canonical_json({
            "schema": "web-bridge-prebuilt-package/v1",
            "project_id": project_id,
            "source_root": str(source_root),
            "git_head": git.head(),
            "git_tree": git.tree(),
            "source_manifest_sha256": source_manifest["manifest_sha256"],
            "created_at": utcnow(),
        }) + "\n").encode("utf-8")
        entries["SOURCE_MANIFEST.json"] = (canonical_json(source_manifest) + "\n").encode("utf-8")
        report = deterministic_zip(entries, output)
        digest = self.artifacts.put_bytes(output.read_bytes())
        package_id = self.store.record_package(project_id, "PrebuiltPackage", digest, report["manifest_sha256"], git.head())
        return {**report, "artifact_digest": digest, "package_id": package_id}


def boot_id() -> str:
    path = Path("/proc/sys/kernel/random/boot_id")
    return path.read_text(encoding="utf-8").strip() if path.exists() else "unknown-boot"


def process_start_ticks(pid: int) -> int | None:
    path = Path(f"/proc/{pid}/stat")
    try:
        text = path.read_text(encoding="utf-8")
        close = text.rfind(")")
        rest = text[close + 2:].split()
        return int(rest[19])
    except (OSError, ValueError, IndexError):
        return None


def process_matches(pid: int | None, expected_boot: str | None, expected_ticks: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    if expected_boot and expected_boot != boot_id():
        return False
    actual = process_start_ticks(pid)
    return actual is not None and expected_ticks is not None and actual == expected_ticks


class EffectExecutor:
    def __init__(self, request: EffectRequest):
        self.request = request
        self.project_root = Path(request.project_root).resolve(strict=True)
        self.state_dir = Path(request.state_dir).resolve()
        self.artifacts = ArtifactStore(self.state_dir / "artifacts")

    def _capture_process(self, argv: Sequence[str], cwd: Path, timeout: int, extra_env: Mapping[str, str] | None = None) -> tuple[int, str, str]:
        proc = subprocess.run(
            list(argv),
            cwd=cwd,
            shell=False,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            env=sanitized_environment(self.request.environment_allowlist, extra_env),
        )
        return proc.returncode, proc.stdout, proc.stderr

    def _terminal_result(
        self,
        started_at: str,
        status: str,
        exit_code: int | None,
        stdout: str,
        stderr: str,
        data: dict[str, Any],
        error: dict[str, Any] | None,
    ) -> EffectResult:
        stdout_digest = self.artifacts.put_text(stdout) if stdout else None
        stderr_digest = self.artifacts.put_text(stderr) if stderr else None
        web_stdout, web_stdout_truncated, web_stdout_sha256 = bounded_web_text(
            stdout, self.request.web_output_max_bytes
        )
        web_stderr, web_stderr_truncated, web_stderr_sha256 = bounded_web_text(
            stderr, self.request.web_output_max_bytes
        )
        return EffectResult(
            PROTOCOL_VERSION,
            self.request.effect_key,
            self.request.task_id,
            status,
            started_at,
            utcnow(),
            exit_code,
            stdout_digest,
            stderr_digest,
            data,
            error,
            web_stdout=web_stdout,
            web_stdout_truncated=web_stdout_truncated,
            web_stdout_sha256=web_stdout_sha256,
            web_stderr=web_stderr,
            web_stderr_truncated=web_stderr_truncated,
            web_stderr_sha256=web_stderr_sha256,
        )

    def execute(self) -> EffectResult:
        started_at = utcnow()
        try:
            action = self.request.action
            payload = self.request.payload
            data: dict[str, Any] = {}
            exit_code: int | None = 0
            stdout = ""
            stderr = ""
            if action == "run_argv":
                reject_unknown(payload, {"argv", "cwd", "timeout_seconds", "environment"}, "run_argv payload")
                argv = validate_argv(payload.get("argv"), self.request.command_allowlist)
                cwd = resolve_contained(self.project_root, payload.get("cwd", "."), must_exist=True)
                timeout = int(payload.get("timeout_seconds", self.request.timeout_seconds))
                if not 1 <= timeout <= self.request.timeout_seconds:
                    raise SecurityError("requested timeout exceeds authorized timeout")
                additions = require_object(payload.get("environment", {}), "environment")
                exit_code, stdout, stderr = self._capture_process(argv, cwd, timeout, {str(k): str(v) for k, v in additions.items()})
                data = {"argv": argv, "cwd": str(cwd)}
            elif action in {"git_status", "git_diff", "git_checkpoint"}:
                git = GitAdapter(self.project_root, self.request.environment_allowlist)
                if action == "git_status":
                    reject_unknown(payload, set(), "git_status payload")
                    data = git.status()
                elif action == "git_diff":
                    reject_unknown(payload, {"staged"}, "git_diff payload")
                    stdout = git.diff(bool(payload.get("staged", False)))
                    data = {"staged": bool(payload.get("staged", False))}
                else:
                    reject_unknown(payload, {"checkpoint_branch", "protected_branches", "paths", "message"}, "git_checkpoint payload")
                    data = git.checkpoint(
                        str(payload["checkpoint_branch"]),
                        list(payload.get("protected_branches", ["main", "master"])),
                        list(payload["paths"]),
                        str(payload["message"]),
                    )
            elif action == "run_agent":
                reject_unknown(payload, {"adapter", "prompt", "cwd", "timeout_seconds", "environment"}, "run_agent payload")
                name = str(payload.get("adapter", ""))
                adapter = self.request.agent_adapters.get(name)
                if not isinstance(adapter, dict):
                    raise ContractError(f"unknown agent adapter: {name}")
                template = adapter.get("argv")
                if not isinstance(template, list) or not template or not all(isinstance(x, str) for x in template):
                    raise ContractError(f"agent adapter {name} has no argv template")
                cwd = resolve_contained(self.project_root, payload.get("cwd", "."), must_exist=True)
                prompt = str(payload.get("prompt", ""))
                if not prompt or len(prompt.encode("utf-8")) > 2_000_000:
                    raise ContractError("agent prompt must be 1..2,000,000 UTF-8 bytes")
                io_dir = self.state_dir / "effects" / self.request.effect_key / "agent"
                io_dir.mkdir(parents=True, exist_ok=True)
                prompt_file = io_dir / "prompt.md"
                output_file = io_dir / "output.txt"
                atomic_write(prompt_file, prompt.encode("utf-8"))
                replacements = {
                    "{prompt_file}": str(prompt_file),
                    "{output_file}": str(output_file),
                    "{worktree}": str(cwd),
                }
                argv = []
                for token in template:
                    rendered = token
                    for marker, value in replacements.items():
                        rendered = rendered.replace(marker, value)
                    argv.append(rendered)
                if Path(argv[0]).name.lower() in {"sh", "bash", "cmd", "powershell", "pwsh"}:
                    raise SecurityError("agent adapter may not invoke a shell")
                timeout = int(payload.get("timeout_seconds", self.request.timeout_seconds))
                exit_code, stdout, stderr = self._capture_process(
                    argv, cwd, timeout, {str(k): str(v) for k, v in require_object(payload.get("environment", {}), "environment").items()}
                )
                if output_file.exists():
                    stdout = output_file.read_text(encoding="utf-8", errors="replace")
                data = {"adapter": name, "argv0": argv[0], "cwd": str(cwd)}
            elif action in {"build_state_package", "build_prebuilt_package"}:
                config = BridgeConfig(
                    state_dir=self.state_dir,
                    artifact_dir=self.state_dir / "artifacts",
                    allowed_project_roots=(self.project_root,),
                    command_allowlist=tuple(self.request.command_allowlist),
                    environment_allowlist=tuple(self.request.environment_allowlist),
                    protected_branches=("main", "master"),
                    effect_timeout_seconds=self.request.timeout_seconds,
                    agent_adapters=self.request.agent_adapters,
                    web={},
                )
                store = Store(self.state_dir / "bridge.sqlite3")
                try:
                    builder = PackageBuilder(config, store, self.artifacts)
                    output = resolve_contained(self.project_root, payload.get("output", f"{action}.zip"), must_exist=False)
                    if action == "build_state_package":
                        reject_unknown(payload, {"output"}, "build_state_package payload")
                        data = builder.build_state_package(self.request.project_id, output)
                    else:
                        reject_unknown(payload, {"output", "source_root"}, "build_prebuilt_package payload")
                        source = resolve_contained(self.project_root, payload.get("source_root", "."), must_exist=True)
                        data = builder.build_prebuilt_package(self.request.project_id, source, output)
                finally:
                    store.close()
            elif action == "doctor":
                reject_unknown(payload, set(), "doctor payload")
                config = BridgeConfig(
                    state_dir=self.state_dir,
                    artifact_dir=self.state_dir / "artifacts",
                    allowed_project_roots=(self.project_root,),
                    command_allowlist=tuple(self.request.command_allowlist),
                    environment_allowlist=tuple(self.request.environment_allowlist),
                    protected_branches=("main", "master"),
                    effect_timeout_seconds=self.request.timeout_seconds,
                    agent_adapters=self.request.agent_adapters,
                    web={},
                )
                data = Doctor(config).run(project_root=self.project_root)
            else:
                raise ContractError(f"unsupported effect action: {action}")
            status = "SUCCEEDED" if exit_code in (0, None) else "FAILED"
            error = None if status == "SUCCEEDED" else {"code": "PROCESS_EXIT", "message": f"process exited {exit_code}"}
            return self._terminal_result(started_at, status, exit_code, stdout, stderr, data, error)
        except subprocess.TimeoutExpired as exc:
            message = str(exc)
            return self._terminal_result(
                started_at, "FAILED", None, "", message, {},
                {"code": "TIMEOUT", "message": message},
            )
        except BaseException as exc:
            message = str(exc)
            return self._terminal_result(
                started_at, "FAILED", None, "", message, {},
                {"code": getattr(exc, "code", exc.__class__.__name__), "message": message},
            )


def run_effect_worker(request_path: Path) -> int:
    request_obj = strict_json_loads(request_path.read_text(encoding="utf-8"))
    request = EffectRequest.from_dict(request_obj)
    effect_root = request_path.parent
    started = {
        "effect_key": request.effect_key,
        "task_id": request.task_id,
        "pid": os.getpid(),
        "boot_id": boot_id(),
        "start_ticks": process_start_ticks(os.getpid()),
        "started_at": utcnow(),
    }
    atomic_json(effect_root / "started.json", started)
    result = EffectExecutor(request).execute()
    atomic_json(effect_root / "result.json", result.as_dict())
    return 0 if result.status == "SUCCEEDED" else 1


class RecoveryManager:
    def __init__(
        self,
        store: Store,
        launch_receipt_grace_seconds: float = DEFAULT_LAUNCH_RECEIPT_GRACE_SECONDS,
    ):
        if not 0.05 <= launch_receipt_grace_seconds <= 60:
            raise ContractError("launch receipt grace outside 0.05..60 seconds")
        self.store = store
        self.launch_receipt_grace_seconds = float(launch_receipt_grace_seconds)

    def _backfill_legacy_web_output(
        self, effect: sqlite3.Row, result: EffectResult
    ) -> EffectResult:
        """Upgrade a complete V3.1.1 receipt without changing its full artifacts."""

        ceiling = DEFAULT_WEB_OUTPUT_MAX_BYTES
        artifact_root = Path(effect["result_path"]).parents[2] / "artifacts"
        request_path = Path(effect["request_path"])
        if request_path.exists():
            request_obj = strict_json_loads(request_path.read_text(encoding="utf-8"))
            request = EffectRequest.from_dict(request_obj)
            if request.effect_key != effect["effect_key"] or request.task_id != effect["task_id"]:
                raise StateError("effect request identity mismatch during legacy result recovery")
            ceiling = request.web_output_max_bytes
        artifacts = ArtifactStore(artifact_root)

        def inline(digest: str | None) -> tuple[str, bool, str]:
            if digest is None:
                return bounded_web_text("", ceiling)
            full_text = artifacts.get_bytes(digest).decode("utf-8", errors="replace")
            return bounded_web_text(full_text, ceiling)

        web_stdout, stdout_truncated, stdout_sha256 = inline(result.stdout_artifact)
        web_stderr, stderr_truncated, stderr_sha256 = inline(result.stderr_artifact)
        return dataclasses.replace(
            result,
            web_stdout=web_stdout,
            web_stdout_truncated=stdout_truncated,
            web_stdout_sha256=stdout_sha256,
            web_stderr=web_stderr,
            web_stderr_truncated=stderr_truncated,
            web_stderr_sha256=stderr_sha256,
        )

    def ingest_result_file(self, effect: sqlite3.Row) -> str:
        path = Path(effect["result_path"])
        obj = strict_json_loads(path.read_text(encoding="utf-8"))
        if not isinstance(obj, dict):
            raise ContractError("effect result must be an object")
        web_fields = {
            "web_stdout", "web_stdout_truncated", "web_stdout_sha256",
            "web_stderr", "web_stderr_truncated", "web_stderr_sha256",
        }
        is_legacy_result = not (web_fields & set(obj))
        result = EffectResult.from_dict(obj)
        if result.effect_key != effect["effect_key"] or result.task_id != effect["task_id"]:
            raise StateError("effect result identity mismatch")
        if is_legacy_result:
            result = self._backfill_legacy_web_output(effect, result)
        return self.store.complete_effect(result)

    def reconcile(self) -> list[dict[str, Any]]:
        observations: list[dict[str, Any]] = []
        for effect in self.store.pending_effects():
            result_path = Path(effect["result_path"])
            started_path = Path(effect["started_path"])
            if result_path.exists():
                message_id = self.ingest_result_file(effect)
                observations.append({"effect_key": effect["effect_key"], "decision": "INGESTED", "message_id": message_id})
                continue
            if started_path.exists():
                started = strict_json_loads(started_path.read_text(encoding="utf-8"))
                if started.get("effect_key") != effect["effect_key"] or started.get("task_id") != effect["task_id"]:
                    self.store.mark_ambiguous(effect["effect_key"], "started receipt identity mismatch")
                    observations.append({"effect_key": effect["effect_key"], "decision": "AMBIGUOUS_IDENTITY"})
                    continue
                self.store.mark_effect_running(effect["effect_key"], started)
                if process_matches(started.get("pid"), started.get("boot_id"), started.get("start_ticks")):
                    observations.append({"effect_key": effect["effect_key"], "decision": "STILL_RUNNING"})
                else:
                    self.store.mark_ambiguous(effect["effect_key"], "worker no longer observable after started receipt")
                    observations.append({"effect_key": effect["effect_key"], "decision": "AMBIGUOUS_NO_RESULT"})
            else:
                if effect["state"] == "PREPARED":
                    observations.append({"effect_key": effect["effect_key"], "decision": "SAFE_NOT_STARTED"})
                else:
                    launch_age = (
                        dt.datetime.now(UTC) - parse_utc(effect["updated_at"], "effect.updated_at")
                    ).total_seconds()
                    if launch_age < self.launch_receipt_grace_seconds:
                        observations.append({
                            "effect_key": effect["effect_key"],
                            "decision": "AWAITING_START_RECEIPT",
                        })
                    else:
                        self.store.mark_ambiguous(
                            effect["effect_key"],
                            "launch was authorized but no started receipt exists after bounded grace",
                        )
                        observations.append({"effect_key": effect["effect_key"], "decision": "AMBIGUOUS_LAUNCH_GAP"})
        return observations
