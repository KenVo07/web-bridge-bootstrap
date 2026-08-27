
@dataclasses.dataclass(frozen=True)
class TransportControl:
    """One causally related transport observation, preserving ACK-before-command order."""

    conversation_id: str | None
    ack_token: str | None
    command_text: str | None
    provider_message_id: str | None = None
    author_role: str | None = None


class Transport(Protocol):
    def poll_controls(self, limit: int = 100) -> list[TransportControl]: ...
    def deliver(self, message_id: str, framed_result: str) -> None: ...


class SpoolTransport:
    """Deterministic filesystem transport used for production fallback and tests.

    Producers atomically place one UTF-8 command frame per file in ``inbox``.
    Results are atomically written to ``outbox/<message_id>.txt``. Acknowledgers
    place the exact ack token as a filename in ``acks`` and should put the logical
    conversation ID in the file body. Empty V3.1.1 ACK files remain compatible
    and are rebound to the unique durable outbox conversation before transition.
    Consumed command and ack files are renamed into durable processed directories,
    so a daemon crash cannot silently lose an input.
    """

    def __init__(self, root: Path):
        self.root = root
        self.inbox = root / "inbox"
        self.outbox = root / "outbox"
        self.acks = root / "acks"
        self.processed = root / "processed"
        self.acked = root / "acked"
        for path in (self.inbox, self.outbox, self.acks, self.processed, self.acked):
            path.mkdir(parents=True, exist_ok=True)

    def poll_commands(self, limit: int = 100) -> list[str]:
        commands: list[str] = []
        for path in sorted(self.inbox.glob("*.txt"))[:limit]:
            if path.is_symlink():
                raise SecurityError(f"spool symlink forbidden: {path}")
            data = path.read_text(encoding="utf-8")
            digest = sha256_bytes(data.encode("utf-8"))
            target = self.processed / f"{path.stem}.{digest[:16]}.txt"
            try:
                os.replace(path, target)
            except FileNotFoundError:
                continue
            commands.append(data)
        return commands

    def poll_controls(self, limit: int = 100) -> list[TransportControl]:
        controls = self._poll_ack_controls(limit)
        remaining = max(0, limit - len(controls))
        controls.extend(
            TransportControl(None, None, raw) for raw in self.poll_commands(remaining)
        )
        return controls[:limit]

    def deliver(self, message_id: str, framed_result: str) -> None:
        require_id(message_id, "message_id")
        target = self.outbox / f"{message_id}.txt"
        data = framed_result.encode("utf-8")
        if target.exists():
            if target.read_bytes() != data:
                raise StateError(f"conflicting spool delivery: {message_id}")
            return
        atomic_write(target, data)

    def poll_ack_tokens(self, limit: int = 100) -> list[str]:
        return [
            control.ack_token for control in self._poll_ack_controls(limit)
            if control.ack_token is not None
        ]

    def _poll_ack_controls(self, limit: int) -> list[TransportControl]:
        controls: list[TransportControl] = []
        for path in sorted(self.acks.iterdir())[:limit]:
            if not path.is_file() or path.is_symlink():
                continue
            token = path.name
            require_id(token, "ack_token")
            conversation_text = path.read_text(encoding="utf-8").strip()
            conversation_id = (
                require_id(conversation_text, "conversation_id")
                if conversation_text else None
            )
            target = self.acked / token
            try:
                os.replace(path, target)
            except FileNotFoundError:
                continue
            controls.append(TransportControl(conversation_id, token, None))
        return controls


@dataclasses.dataclass(frozen=True)
class BrowserMessageSnapshot:
    """One explicitly selected role-scoped browser message observation."""

    page_match_count: int
    conversation_match_count: int
    message_match_count: int
    identity_match_count: int
    content_match_count: int
    text: str
    provider_message_id: str | None
    author_role: str | None = None


# Historical import compatibility for the V3.1.1 pure browser seam.
InboundBrowserSnapshot = BrowserMessageSnapshot


def _normalized_browser_text(text: str) -> str:
    if not isinstance(text, str):
        raise ContractError("browser message content must be text")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _chatgpt_message_identity(
    provider_message_id: str | None, logical_conversation_id: str, normalized_text: str
) -> str:
    if provider_message_id:
        direct = f"chatgpt:{provider_message_id}"
        if ID_RE.fullmatch(direct):
            return direct
        digest = sha256_bytes(provider_message_id.encode("utf-8"))
        return f"chatgpt-id:{digest}"
    digest = sha256_bytes(
        logical_conversation_id.encode("utf-8") + b"\0" + normalized_text.encode("utf-8")
    )
    return f"chatgpt-content:{digest}"


def _validate_browser_snapshot(
    snapshot: BrowserMessageSnapshot,
    *,
    role_label: str,
    required_role: str | None = None,
) -> bool:
    if snapshot.page_match_count != 1:
        raise StateError(f"expected exactly one configured browser page; got {snapshot.page_match_count}")
    if snapshot.conversation_match_count != 1:
        raise StateError(
            f"expected exactly one configured conversation container; got {snapshot.conversation_match_count}"
        )
    if snapshot.message_match_count == 0:
        return False
    if snapshot.message_match_count != 1:
        raise StateError(
            f"expected at most one {role_label} message match; got {snapshot.message_match_count}"
        )
    if snapshot.identity_match_count != 1:
        raise StateError(
            f"expected exactly one {role_label} identity match; got {snapshot.identity_match_count}"
        )
    if snapshot.content_match_count != 1:
        raise StateError(
            f"expected exactly one {role_label} content match; got {snapshot.content_match_count}"
        )
    if required_role is not None and snapshot.author_role != required_role:
        raise SecurityError(
            f"{role_label} must be {required_role}-authored; got {snapshot.author_role!r}"
        )
    return True


def bounded_inbound_commands(
    snapshot: BrowserMessageSnapshot, logical_conversation_id: str
) -> list[str]:
    """Convert one tightly scoped ChatGPT message observation into at most one frame.

    Invalid command-looking text is returned unchanged so the normal strict bridge
    parser records its rejection. Prose with no command marker is inert. Browser
    selector ambiguity is fatal before any text can enter the durable state machine.
    """

    require_id(logical_conversation_id, "logical_conversation_id")
    if not _validate_browser_snapshot(snapshot, role_label="inbound"):
        return []

    text = _normalized_browser_text(snapshot.text)
    if COMMAND_BEGIN not in text and COMMAND_END not in text:
        return []
    try:
        command = CommandEnvelope.parse_frame(text)
    except ContractError:
        return [text]
    if command.conversation_id != logical_conversation_id:
        raise ContractError("browser command conversation_id does not match configured logical conversation")
    if command.source.get("provider") != "chatgpt":
        raise ContractError("browser command source.provider must be chatgpt")

    source = dict(command.source)
    source["provider"] = "chatgpt"
    source["message_id"] = _chatgpt_message_identity(
        snapshot.provider_message_id, logical_conversation_id, text
    )
    rebound = dataclasses.replace(command, source=source)
    return [rebound.framed()]


def bounded_inbound_controls(
    snapshot: BrowserMessageSnapshot, logical_conversation_id: str
) -> list[TransportControl]:
    """Convert one exact assistant-authored DOM turn into one causal control."""

    require_id(logical_conversation_id, "logical_conversation_id")
    if not _validate_browser_snapshot(
        snapshot, role_label="supervisor inbound", required_role="assistant"
    ):
        return []

    text = _normalized_browser_text(snapshot.text)
    if CONTROL_BEGIN not in text and CONTROL_END not in text:
        return []
    control = SupervisorControl.parse_frame(text)
    if control.conversation_id != logical_conversation_id:
        raise ContractError("browser control conversation_id does not match configured logical conversation")
    rebound_command = control.command
    if rebound_command is not None:
        source = dict(rebound_command.source)
        source["provider"] = "chatgpt"
        source["message_id"] = _chatgpt_message_identity(
            snapshot.provider_message_id, logical_conversation_id, text
        )
        rebound_command = dataclasses.replace(rebound_command, source=source)
    return [TransportControl(
        conversation_id=control.conversation_id,
        ack_token=control.ack_token,
        command_text=rebound_command.framed() if rebound_command is not None else None,
        provider_message_id=snapshot.provider_message_id,
        author_role=snapshot.author_role,
    )]


class PlaywrightChatGPTTransport:
    """Bounded ChatGPT transport attached to operator-owned Chrome over CDP only."""

    def __init__(self, profile: Mapping[str, Any], *, dry_run: bool = True):
        self.profile = dict(profile)
        self.dry_run = dry_run
        required = {
            "cdp_endpoint", "conversation_url", "conversation_selector",
            "inbound_message_selector", "inbound_identity_selector",
            "inbound_content_selector", "outbound_message_selector",
            "outbound_identity_selector", "outbound_content_selector",
            "logical_conversation_id", "composer_selector", "send_selector",
        }
        missing = required - set(self.profile)
        if missing:
            raise ContractError(f"selector profile missing: {sorted(missing)}")
        if str(self.profile["cdp_endpoint"]) != "http://127.0.0.1:9222":
            raise ContractError("Playwright operational transport requires loopback CDP at http://127.0.0.1:9222")

    def _cdp_page(self, browser: Any) -> tuple[Any | None, int]:
        target = str(self.profile["conversation_url"])
        pages = [page for context in browser.contexts for page in context.pages if page.url == target]
        return (pages[0] if len(pages) == 1 else None, len(pages))

    def _with_cdp_page(self, operation: Any) -> Any:
        from playwright.sync_api import sync_playwright  # type: ignore

        with sync_playwright() as playwright:
            browser = playwright.chromium.connect_over_cdp(str(self.profile["cdp_endpoint"]))
            page, page_count = self._cdp_page(browser)
            if page_count != 1 or page is None:
                raise StateError(f"expected exactly one configured browser page; got {page_count}")
            return operation(page)

    def _message_snapshot(
        self,
        page: Any,
        message_selector: str,
        identity_selector: str,
        content_selector: str,
        disclosure_selector: str | None = None,
    ) -> BrowserMessageSnapshot:
        conversation = page.locator(str(self.profile["conversation_selector"]))
        conversation_count = conversation.count()
        if conversation_count != 1:
            return BrowserMessageSnapshot(1, conversation_count, 0, 0, 0, "", None, None)
        message = conversation.locator(message_selector)
        message_count = message.count()
        if message_count != 1:
            return BrowserMessageSnapshot(1, conversation_count, message_count, 0, 0, "", None, None)
        identity = message.locator(identity_selector)
        identity_count = identity.count()
        if disclosure_selector:
            disclosure = message.locator(disclosure_selector)
            disclosure_count = disclosure.count()
            if disclosure_count > 1:
                raise StateError(
                    f"expected at most one assistant disclosure control; got {disclosure_count}"
                )
            if disclosure_count == 1:
                disclosure.click()
                page.wait_for_timeout(100)
        content = message.locator(content_selector)
        content_count = content.count()
        if identity_count != 1 or content_count != 1:
            return BrowserMessageSnapshot(
                1, conversation_count, message_count, identity_count, content_count, "", None, None
            )
        return BrowserMessageSnapshot(
            1,
            conversation_count,
            message_count,
            identity_count,
            content_count,
            content.inner_text(),
            identity.get_attribute("data-message-id"),
            identity.get_attribute("data-message-author-role"),
        )

    def probe(self) -> dict[str, Any]:
        try:
            import playwright.sync_api  # type: ignore
        except Exception as exc:
            return {
                "status": "YELLOW", "scope": EXECUTABLE_PROBE_SCOPE,
                "reason": f"Playwright unavailable: {exc}", "dry_run": self.dry_run,
            }
        return {
            "status": "YELLOW" if self.dry_run else "GREEN",
            "scope": EXECUTABLE_PROBE_SCOPE,
            "reason": "Playwright import succeeded; live selector probe still required",
            "dry_run": self.dry_run,
        }

    def deliver(self, message_id: str, framed_result: str) -> None:
        if self.dry_run:
            raise StateError("Playwright transport is dry-run; no message sent")
        require_id(message_id, "message_id")
        body = strict_json_loads(extract_single_frame(framed_result, RESULT_BEGIN, RESULT_END))
        if not isinstance(body, dict) or body.get("message_id") != message_id:
            raise ContractError("framed result message_id does not match durable delivery identity")
        if body.get("conversation_id") != self.profile["logical_conversation_id"]:
            raise ContractError("framed result conversation_id does not match configured logical conversation")

        def operate(page: Any) -> None:
            if self._outbound_state(page, message_id, framed_result) == "EXACT":
                return
            timeout_ms = int(self.profile.get("selector_timeout_ms", 30000))
            composer = page.locator(str(self.profile["composer_selector"]))
            if composer.count() != 1:
                raise StateError(f"expected exactly one composer; got {composer.count()}")
            composer.wait_for(state="visible", timeout=timeout_ms)
            composer.fill(framed_result)
            sender = page.locator(str(self.profile["send_selector"]))
            if sender.count() != 1:
                raise StateError(f"expected exactly one send control; got {sender.count()}")
            sender.wait_for(state="visible", timeout=timeout_ms)
            sender.click()
            deadline = time.monotonic() + timeout_ms / 1000
            while True:
                if self._outbound_state(page, message_id, framed_result) == "EXACT":
                    return
                if time.monotonic() >= deadline:
                    raise StateError("intended user-authored result did not become exactly visible")
                page.wait_for_timeout(100)

        self._with_cdp_page(operate)

    def _outbound_state(self, page: Any, message_id: str, framed_result: str) -> str:
        snapshot = self._message_snapshot(
            page,
            str(self.profile["outbound_message_selector"]),
            str(self.profile["outbound_identity_selector"]),
            str(self.profile["outbound_content_selector"]),
        )
        if not _validate_browser_snapshot(
            snapshot, role_label="outbound user", required_role="user"
        ):
            return "ABSENT"
        visible = _normalized_browser_text(snapshot.text)
        expected = _normalized_browser_text(framed_result)
        if visible == expected:
            return "EXACT"
        if RESULT_BEGIN in visible or RESULT_END in visible:
            try:
                observed = strict_json_loads(extract_single_frame(visible, RESULT_BEGIN, RESULT_END))
            except ContractError as exc:
                if message_id in visible:
                    raise StateError(f"conflicting visible result for {message_id}") from exc
                raise
            if isinstance(observed, dict) and observed.get("message_id") == message_id:
                raise StateError(f"conflicting visible result for {message_id}")
        if message_id in visible:
            raise StateError(f"conflicting visible result for {message_id}")
        return "ABSENT"

    def poll_controls(self, limit: int = 100) -> list[TransportControl]:
        def operate(page: Any) -> list[TransportControl]:
            snapshot = self._message_snapshot(
                page,
                str(self.profile["inbound_message_selector"]),
                str(self.profile["inbound_identity_selector"]),
                str(self.profile["inbound_content_selector"]),
                str(self.profile["inbound_disclosure_selector"])
                if self.profile.get("inbound_disclosure_selector") else None,
            )
            return bounded_inbound_controls(
                snapshot, str(self.profile["logical_conversation_id"])
            )[:limit]

        return self._with_cdp_page(operate)

    def poll_commands(self, limit: int = 100) -> list[str]:
        return [
            control.command_text for control in self.poll_controls(limit)
            if control.command_text is not None
        ]

    def poll_ack_tokens(self) -> list[str]:
        raise StateError("Playwright ACKs must be consumed causally through poll_controls")


def create_transport(config: BridgeConfig) -> Transport:
    transport = str(config.web.get("transport", "spool"))
    if transport == "spool":
        return SpoolTransport(config.state_dir / "spool")
    if transport == "playwright":
        return PlaywrightChatGPTTransport(
            config.web, dry_run=bool(config.web.get("dry_run", True))
        )
    raise ContractError(f"unsupported web transport: {transport}")


class Doctor:
    def __init__(self, config: BridgeConfig):
        self.config = config

    @staticmethod
    def _probe_command(argv: Sequence[str], timeout: int = 10) -> dict[str, Any]:
        try:
            proc = subprocess.run(
                list(argv), text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=timeout, shell=False, env=sanitized_environment(("PATH", "HOME", "LANG")),
            )
            return {
                "status": "GREEN" if proc.returncode == 0 else "YELLOW",
                "scope": EXECUTABLE_PROBE_SCOPE,
                "exit_code": proc.returncode,
                "output": proc.stdout[:1000],
            }
        except FileNotFoundError:
            return {"status": "YELLOW", "scope": EXECUTABLE_PROBE_SCOPE, "reason": "not installed"}
        except Exception as exc:
            return {"status": "YELLOW", "scope": EXECUTABLE_PROBE_SCOPE, "reason": str(exc)}

    def run(self, project_root: Path | None = None) -> dict[str, Any]:
        checks: dict[str, Any] = {}
        checks["python"] = {
            "status": "GREEN" if sys.version_info >= (3, 11) else "RED",
            "scope": DETERMINISTIC_LOCAL_SCOPE,
            "version": sys.version.split()[0],
            "required": ">=3.11 (3.12 target)",
        }
        try:
            self.config.state_dir.mkdir(parents=True, exist_ok=True)
            probe = self.config.state_dir / ".doctor-write"
            atomic_write(probe, b"ok")
            probe.unlink()
            checks["state_dir"] = {"status": "GREEN", "scope": DETERMINISTIC_LOCAL_SCOPE, "path": str(self.config.state_dir)}
        except Exception as exc:
            checks["state_dir"] = {"status": "RED", "scope": DETERMINISTIC_LOCAL_SCOPE, "reason": str(exc)}
        try:
            conn = sqlite3.connect(":memory:")
            sqlite_version = conn.execute("select sqlite_version()").fetchone()[0]
            conn.close()
            checks["sqlite"] = {"status": "GREEN", "scope": DETERMINISTIC_LOCAL_SCOPE, "version": sqlite_version}
        except Exception as exc:
            checks["sqlite"] = {"status": "RED", "scope": DETERMINISTIC_LOCAL_SCOPE, "reason": str(exc)}
        checks["git"] = self._probe_command(["git", "--version"])
        if project_root is not None:
            try:
                root = authorize_project_root(project_root, self.config.allowed_project_roots)
                checks["project"] = {"status": "GREEN", "scope": DETERMINISTIC_LOCAL_SCOPE, **GitAdapter(root, self.config.environment_allowlist).status()}
            except Exception as exc:
                checks["project"] = {"status": "RED", "scope": DETERMINISTIC_LOCAL_SCOPE, "reason": str(exc)}
        for name, adapter in self.config.agent_adapters.items():
            if not isinstance(adapter, dict) or not isinstance(adapter.get("probe"), list):
                check = {"status": "YELLOW", "scope": EXECUTABLE_PROBE_SCOPE, "reason": "probe argv not configured"}
            else:
                check = self._probe_command([str(x) for x in adapter["probe"]])
            # A successful probe proves the executable exists and answered. It never
            # certifies authenticated execution, output semantics, worktree containment,
            # timeout behavior, or session continuity for the real adapter.
            check["adapter_compatibility"] = "YELLOW"
            check["adapter_compatibility_reason"] = (
                f"{check['scope']} result only; promotion to {REAL_ADAPTER_COMPATIBILITY_SCOPE} GREEN requires the "
                f"recorded no-op canary evidence mandated by {COMPATIBILITY_AUTHORITY_DOC}"
            )
            checks[f"agent:{name}"] = check
        web_transport = str(self.config.web.get("transport", "spool"))
        if web_transport == "playwright":
            try:
                web_check = PlaywrightChatGPTTransport(self.config.web, dry_run=bool(self.config.web.get("dry_run", True))).probe()
            except Exception as exc:
                web_check = {"status": "YELLOW", "scope": EXECUTABLE_PROBE_SCOPE, "reason": str(exc)}
            web_check["adapter_compatibility"] = "YELLOW"
            web_check["adapter_compatibility_reason"] = (
                f"{web_check['scope']} result only; live selector, delivery, and exact-ack canaries required by "
                f"{LIVE_CANARY_RUNBOOK_DOC}"
            )
            checks["web"] = web_check
        else:
            checks["web"] = {"status": "GREEN", "scope": DETERMINISTIC_LOCAL_SCOPE, "transport": "spool"}
        overall = "RED" if any(v.get("status") == "RED" for v in checks.values()) else (
            "YELLOW" if any(v.get("status") == "YELLOW" for v in checks.values()) else "GREEN"
        )
        return {
            "schema": "web-bridge-doctor/v1",
            "overall": overall,
            "overall_scope": EXECUTABLE_PROBE_SCOPE,
            "real_adapter_compatibility": {
                "status": "YELLOW",
                "scope": REAL_ADAPTER_COMPATIBILITY_SCOPE,
                "authority": COMPATIBILITY_AUTHORITY_DOC,
                "promotion_evidence": LIVE_CANARY_RUNBOOK_DOC,
                "reason": (
                    "Doctor performs local executable-presence, version, and configuration probes only. "
                    f"An {EXECUTABLE_PROBE_SCOPE} GREEN check is never {REAL_ADAPTER_COMPATIBILITY_SCOPE} GREEN and "
                    "does not certify live authenticated execution, output semantics, worktree containment, timeout "
                    "behavior, or session continuity."
                ),
            },
            "checks": checks,
            "generated_at": utcnow(),
        }


class Coordinator:
    def __init__(self, config: BridgeConfig, store: Store | None = None, artifacts: ArtifactStore | None = None):
        self.config = config
        self.config.state_dir.mkdir(parents=True, exist_ok=True)
        self.store = store or Store(config.database_path)
        self.artifacts = artifacts or ArtifactStore(config.artifact_dir)
        self.effects_dir = self.config.state_dir / "effects"
        self.effects_dir.mkdir(parents=True, exist_ok=True)

    def close(self) -> None:
        self.store.close()

    def register_project(self, project_id: str, root: Path, checkpoint_branch: str) -> None:
        root = authorize_project_root(root, self.config.allowed_project_roots)
        if checkpoint_branch in self.config.protected_branches:
            raise SecurityError("checkpoint branch may not be protected")
        self.store.register_project(project_id, root, checkpoint_branch, self.config.protected_branches)

    def _assert_preconditions(self, command: CommandEnvelope, project: sqlite3.Row) -> None:
        pre = command.preconditions
        reject_unknown(pre, {"expected_head", "expected_tree", "require_clean", "expected_branch"}, "precondition")
        if not pre:
            return
        git = GitAdapter(Path(project["root"]), self.config.environment_allowlist)
        status = git.status()
        if "expected_head" in pre and pre["expected_head"] != status["head"]:
            raise StateError(f"HEAD precondition failed: expected={pre['expected_head']} actual={status['head']}")
        if "expected_tree" in pre and pre["expected_tree"] != status["tree"]:
            raise StateError(f"tree precondition failed: expected={pre['expected_tree']} actual={status['tree']}")
        if "expected_branch" in pre and pre["expected_branch"] != status["branch"]:
            raise StateError(f"branch precondition failed: expected={pre['expected_branch']} actual={status['branch']}")
        if pre.get("require_clean") and not status["clean"]:
            raise StateError("clean worktree precondition failed")

    def process_control(self, control: TransportControl) -> dict[str, Any]:
        """Apply one observed control causally: exact scoped ACK, then command."""

        if control.author_role == "user":
            raise SecurityError("user-authored content is not supervisor authority")
        parsed_command = (
            CommandEnvelope.parse_frame(control.command_text)
            if control.command_text is not None else None
        )
        acknowledged: bool | None = None
        control_conversation = control.conversation_id
        if control.ack_token is not None:
            if control_conversation is None:
                control_conversation = self.store.acknowledgement_conversation(control.ack_token)
            if control_conversation is None:
                raise ContractError("invalid acknowledgement token")
            if (
                parsed_command is not None
                and parsed_command.conversation_id != control_conversation
            ):
                raise ContractError("transport control and command conversation_id differ")
            acknowledged = self.store.acknowledge(control.ack_token, control_conversation)
            if not acknowledged:
                raise ContractError("invalid or cross-conversation acknowledgement token")

        command_result: dict[str, Any] | None = None
        if parsed_command is not None:
            if control_conversation is not None and parsed_command.conversation_id != control_conversation:
                raise ContractError("transport control and command conversation_id differ")
            duplicate = self.store.find_duplicate(parsed_command)
            if duplicate is None and self.store.has_unacknowledged_result(parsed_command.conversation_id):
                raise StateError("conversation has an older unacknowledged result")
            command_result = self.dispatch_text(control.command_text)
        return {"acknowledged": acknowledged, "command": command_result}

    def dispatch_text(self, text: str) -> dict[str, Any]:
        command = CommandEnvelope.parse_frame(text)
        command.assert_not_expired()
        project = self.store.project(command.project_id)
        root = authorize_project_root(Path(project["root"]), self.config.allowed_project_roots)
        self._assert_preconditions(command, project)
        if command.action in MUTATING_ACTIONS:
            GitAdapter(root, self.config.environment_allowlist).assert_checkpoint_branch(
                project["checkpoint_branch"], json.loads(project["protected_branches_json"])
            )
        accepted = self.store.accept(command, self.effects_dir)
        if accepted["accepted"]:
            task = accepted["task"]
            request = EffectRequest(
                protocol_version=PROTOCOL_VERSION,
                effect_key=task["effect_key"],
                task_id=task["task_id"],
                project_id=task["project_id"],
                action=task["action"],
                payload=command.payload,
                project_root=str(root),
                state_dir=str(self.config.state_dir.resolve()),
                timeout_seconds=self.config.effect_timeout_seconds,
                command_allowlist=list(self.config.command_allowlist),
                environment_allowlist=list(self.config.environment_allowlist),
                agent_adapters=self.config.agent_adapters,
                created_at=utcnow(),
                web_output_max_bytes=self.config.web_output_max_bytes,
            )
            effect = self.store.effect(task["effect_key"])
            atomic_json(Path(effect["request_path"]), request.as_dict())
        return accepted

    def spawn_prepared(self, limit: int = 1) -> list[dict[str, Any]]:
        launched: list[dict[str, Any]] = []
        rows = list(self.store.connection.execute(
            "SELECT * FROM effects WHERE state='PREPARED' ORDER BY created_at LIMIT ?", (limit,)
        ))
        module = Path(__file__).resolve()
        for effect in rows:
            request_path = Path(effect["request_path"])
            if not request_path.exists():
                self.store.mark_ambiguous(effect["effect_key"], "authorized request file missing")
                continue
            with self.store.transaction() as tx:
                claimed = tx.execute(
                    "UPDATE effects SET state='LAUNCHING',updated_at=? WHERE effect_key=? AND state='PREPARED'",
                    (utcnow(), effect["effect_key"]),
                ).rowcount
                if claimed != 1:
                    continue
                tx.execute(
                    "UPDATE tasks SET state='RUNNING',updated_at=? WHERE task_id=? AND state='PREPARED'",
                    (utcnow(), effect["task_id"]),
                )
            try:
                proc = subprocess.Popen(
                    [sys.executable, str(module), "effect-worker", str(request_path)],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                    close_fds=True,
                    cwd="/",
                    env=sanitized_environment(self.config.environment_allowlist, {"PYTHONUNBUFFERED": "1"} if "PYTHONUNBUFFERED" in self.config.environment_allowlist else None),
                )
            except BaseException:
                with self.store.transaction() as tx:
                    tx.execute("UPDATE effects SET state='PREPARED',updated_at=? WHERE effect_key=? AND state='LAUNCHING'", (utcnow(), effect["effect_key"]))
                    tx.execute("UPDATE tasks SET state='PREPARED',updated_at=? WHERE task_id=? AND state='RUNNING'", (utcnow(), effect["task_id"]))
                raise
            launched.append({"effect_key": effect["effect_key"], "pid": proc.pid})
        return launched

    def reconcile(self) -> list[dict[str, Any]]:
        observations = RecoveryManager(
            self.store, self.config.launch_receipt_grace_seconds
        ).reconcile()
        for observation in observations:
            self.store.observe("RECOVERY_DECISION", observation)
        return observations

    def deliver_outbox(self, transport: Transport, limit: int = 100) -> list[str]:
        delivered: list[str] = []
        for row in self.store.outbox_pending(limit):
            payload = json.loads(row["payload_json"])
            framed = f"{RESULT_BEGIN}\n{canonical_json(payload)}\n{RESULT_END}"
            try:
                transport.deliver(row["message_id"], framed)
            except BridgeError as exc:
                # The transport refused to act on unprovable outbound state. It
                # delivered nothing and marked nothing sent, so the durable row
                # is unchanged and the exact same message stays deliverable once
                # the browser is provable again. Stop this pass rather than
                # continue against half-trusted DOM state.
                raise TransportDeliveryError(
                    str(exc),
                    message_id=str(row["message_id"]),
                    cause_code=getattr(exc, "code", exc.__class__.__name__),
                    delivered=delivered,
                ) from exc
            self.store.mark_sent(row["message_id"])
            delivered.append(row["message_id"])
        return delivered

    def tick(self, transport: Transport | None = None) -> dict[str, Any]:
        """One cycle of durable work.

        Recovery and launch remain fail-hard: a reconcile or spawn failure, and
        any database/integrity/programming fault, still propagates. Only a
        fail-closed outbound delivery refusal is converted into a structured
        per-cycle ``delivery_error`` so daemon liveness does not depend on the
        browser being provable. Nothing is marked delivered or acknowledged, no
        effect is rerun, and the durable outbox row is preserved for retry.
        """

        recovery = self.reconcile()
        launched = self.spawn_prepared(limit=1)
        delivered: list[str] = []
        delivery_error: dict[str, Any] | None = None
        if transport is not None:
            try:
                delivered = self.deliver_outbox(transport)
            except TransportDeliveryError as exc:
                delivered = list(exc.delivered)
                delivery_error = exc.as_dict()
                self.store.observe("DELIVERY_SUPPRESSED", delivery_error)
        return {
            "recovery": recovery,
            "launched": launched,
            "delivered": delivered,
            "delivery_error": delivery_error,
            "at": utcnow(),
        }


class BridgeDaemon:
    def __init__(self, coordinator: Coordinator, transport: Transport, poll_seconds: float = 1.0):
        self.coordinator = coordinator
        self.transport = transport
        self.poll_seconds = max(0.05, poll_seconds)
        self.stopping = False

    def stop(self, *_: Any) -> None:
        self.stopping = True

    def one_cycle(self) -> dict[str, Any]:
        accepted: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []
        try:
            controls = self.transport.poll_controls()
        except Exception as exc:
            controls = []
            rejected.append({"code": getattr(exc, "code", exc.__class__.__name__), "message": str(exc)})
            tick = self.coordinator.tick(None)
            return {"accepted": accepted, "rejected": rejected, **tick}
        for control in controls:
            try:
                accepted.append(self.coordinator.process_control(control))
            except Exception as exc:
                rejected.append({"code": getattr(exc, "code", exc.__class__.__name__), "message": str(exc)})
        tick = self.coordinator.tick(self.transport)
        return {"accepted": accepted, "rejected": rejected, **tick}

    def run(self) -> None:
        signal.signal(signal.SIGTERM, self.stop)
        signal.signal(signal.SIGINT, self.stop)
        while not self.stopping:
            self.one_cycle()
            time.sleep(self.poll_seconds)


def command_schema() -> dict[str, Any]:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://web-bridge.local/schema/command-envelope-v1.json",
        "title": "Web Bridge Command Envelope V1",
        "type": "object",
        "additionalProperties": False,
        "required": [
            "protocol_version", "command_id", "project_id", "conversation_id", "action",
            "payload", "idempotency_key", "issued_at", "deadline", "preconditions", "source",
        ],
        "properties": {
            "protocol_version": {"const": 1},
            "command_id": {"type": "string", "pattern": ID_RE.pattern},
            "project_id": {"type": "string", "pattern": ID_RE.pattern},
            "conversation_id": {"type": "string", "pattern": ID_RE.pattern},
            "action": {"enum": sorted(ALLOWED_ACTIONS)},
            "payload": {"type": "object"},
            "idempotency_key": {"type": "string", "pattern": ID_RE.pattern},
            "issued_at": {"type": "string", "format": "date-time"},
            "deadline": {"type": "string", "format": "date-time"},
            "preconditions": {"type": "object", "additionalProperties": False, "properties": {
                "expected_head": {"type": "string"}, "expected_tree": {"type": "string"},
                "expected_branch": {"type": "string"}, "require_clean": {"type": "boolean"},
            }},
            "source": {"type": "object"},
        },
    }


def supervisor_control_schema() -> dict[str, Any]:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://web-bridge.local/schema/supervisor-control-v1.json",
        "title": "Web Bridge Supervisor Control V1",
        "type": "object",
        "additionalProperties": False,
        "required": ["protocol_version", "conversation_id", "ack_token", "command"],
        "properties": {
            "protocol_version": {"const": 1},
            "conversation_id": {"type": "string", "pattern": ID_RE.pattern},
            "ack_token": {
                "oneOf": [
                    {"type": "string", "pattern": ID_RE.pattern},
                    {"type": "null"},
                ]
            },
            "command": {"oneOf": [command_schema(), {"type": "null"}]},
        },
        "anyOf": [
            {"properties": {"ack_token": {"type": "string"}}},
            {"properties": {"command": {"type": "object"}}},
        ],
    }


def effect_request_schema() -> dict[str, Any]:
    fields = [f.name for f in dataclasses.fields(EffectRequest)]
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://web-bridge.local/schema/effect-request-v1.json",
        "type": "object", "additionalProperties": False,
        "required": [field for field in fields if field != "web_output_max_bytes"],
        "properties": {
            "protocol_version": {"const": 1},
            "effect_key": {"type": "string", "pattern": ID_RE.pattern},
            "task_id": {"type": "string", "pattern": ID_RE.pattern},
            "project_id": {"type": "string", "pattern": ID_RE.pattern},
            "action": {"type": "string", "enum": sorted(ALLOWED_ACTIONS)},
            "payload": {"type": "object"},
            "project_root": {"type": "string"},
            "state_dir": {"type": "string"},
            "timeout_seconds": {"type": "integer", "minimum": 1, "maximum": 86400},
            "command_allowlist": {"type": "array", "items": {"type": "string"}},
            "environment_allowlist": {"type": "array", "items": {"type": "string"}},
            "agent_adapters": {"type": "object"},
            "created_at": {"type": "string", "format": "date-time"},
            "web_output_max_bytes": {
                "type": "integer", "minimum": 1, "maximum": MAX_WEB_OUTPUT_MAX_BYTES,
            },
        },
    }


def effect_result_schema() -> dict[str, Any]:
    fields = [f.name for f in dataclasses.fields(EffectResult)]
    optional_web_fields = {
        "web_stdout", "web_stdout_truncated", "web_stdout_sha256",
        "web_stderr", "web_stderr_truncated", "web_stderr_sha256",
    }
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://web-bridge.local/schema/effect-result-v1.json",
        "type": "object", "additionalProperties": False,
        "required": [field for field in fields if field not in optional_web_fields],
        "properties": {
            "protocol_version": {"const": 1},
            "effect_key": {"type": "string", "pattern": ID_RE.pattern},
            "task_id": {"type": "string", "pattern": ID_RE.pattern},
            "status": {"enum": ["SUCCEEDED", "FAILED", "CANCELLED"]},
            "started_at": {"type": "string", "format": "date-time"},
            "finished_at": {"type": "string", "format": "date-time"},
            "exit_code": {"type": ["integer", "null"]},
            "stdout_artifact": {"type": ["string", "null"]},
            "stderr_artifact": {"type": ["string", "null"]},
            "data": {"type": "object"},
            "error": {"type": ["object", "null"]},
            "web_stdout": {"type": "string"},
            "web_stdout_truncated": {"type": "boolean"},
            "web_stdout_sha256": {"type": "string", "pattern": HEX64_RE.pattern},
            "web_stderr": {"type": "string"},
            "web_stderr_truncated": {"type": "boolean"},
            "web_stderr_sha256": {"type": "string", "pattern": HEX64_RE.pattern},
        },
    }


def state_package_schema() -> dict[str, Any]:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://web-bridge.local/schema/state-package-v1.json",
        "type": "object", "additionalProperties": False,
        "required": ["schema", "project_id", "project_root", "created_at"],
        "properties": {
            "schema": {"const": "web-bridge-state-package/v1"},
            "project_id": {"type": "string"}, "project_root": {"type": "string"},
            "created_at": {"type": "string", "format": "date-time"},
        },
    }


def prebuilt_package_schema() -> dict[str, Any]:
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": "https://web-bridge.local/schema/prebuilt-package-v1.json",
        "type": "object", "additionalProperties": False,
        "required": ["schema", "project_id", "source_root", "git_head", "git_tree", "source_manifest_sha256", "created_at"],
        "properties": {
            "schema": {"const": "web-bridge-prebuilt-package/v1"},
            "project_id": {"type": "string"}, "source_root": {"type": "string"},
            "git_head": {"type": "string"}, "git_tree": {"type": "string"},
            "source_manifest_sha256": {"type": "string", "pattern": HEX64_RE.pattern},
            "created_at": {"type": "string", "format": "date-time"},
        },
    }


def export_schemas(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    documents = {
        "command-envelope-v1.json": command_schema(),
        "supervisor-control-v1.json": supervisor_control_schema(),
        "effect-request-v1.json": effect_request_schema(),
        "effect-result-v1.json": effect_result_schema(),
        "state-package-v1.json": state_package_schema(),
        "prebuilt-package-v1.json": prebuilt_package_schema(),
    }
    for name, document in documents.items():
        atomic_write(directory / name, (json.dumps(document, indent=2, sort_keys=True) + "\n").encode("utf-8"), mode=0o644)


def load_config(path: str | None) -> BridgeConfig:
    return BridgeConfig.from_toml(Path(path)) if path else BridgeConfig.default()


def cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="web-bridge", description="Durable local Web Bridge Bootstrap V3.1")
    parser.add_argument("--config", help="TOML configuration path")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init")
    register = sub.add_parser("register-project")
    register.add_argument("project_id")
    register.add_argument("root")
    register.add_argument("checkpoint_branch")
    dispatch = sub.add_parser("dispatch")
    dispatch.add_argument("file", nargs="?", default="-")
    sub.add_parser("tick")
    daemon = sub.add_parser("daemon")
    daemon.add_argument("--poll-seconds", type=float, default=1.0)
    doctor = sub.add_parser("doctor")
    doctor.add_argument("--project-root")
    sub.add_parser("recover")
    ack = sub.add_parser("ack")
    ack.add_argument("ack_token")
    status = sub.add_parser("status")
    status.add_argument("--project-id")
    schemas = sub.add_parser("export-schemas")
    schemas.add_argument("directory")
    worker = sub.add_parser("effect-worker")
    worker.add_argument("request_path")
    rotate = sub.add_parser("rotate-transport")
    rotate.add_argument("conversation_id")
    rotate.add_argument("provider")
    rotate.add_argument("locator", nargs="?")
    resolve = sub.add_parser("resolve-ambiguous")
    resolve.add_argument("effect_key")
    resolve.add_argument("result_file")
    return parser


def cli(argv: Sequence[str] | None = None) -> int:
    args = cli_parser().parse_args(argv)
    if args.command == "effect-worker":
        return run_effect_worker(Path(args.request_path))
    config = load_config(args.config)
    if args.command == "doctor":
        report = Doctor(config).run(Path(args.project_root).resolve() if args.project_root else None)
        print(json.dumps(report, indent=2, sort_keys=True))
        return 0 if report["overall"] != "RED" else 2
    if args.command == "export-schemas":
        export_schemas(Path(args.directory))
        return 0
    coordinator = Coordinator(config)
    try:
        if args.command == "init":
            print(canonical_json({"state_dir": str(config.state_dir), "database": str(config.database_path), "version": VERSION}))
        elif args.command == "register-project":
            coordinator.register_project(args.project_id, Path(args.root), args.checkpoint_branch)
            print(canonical_json({"registered": args.project_id}))
        elif args.command == "dispatch":
            text = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
            print(json.dumps(coordinator.dispatch_text(text), indent=2, sort_keys=True))
        elif args.command == "tick":
            transport = create_transport(config)
            print(json.dumps(coordinator.tick(transport), indent=2, sort_keys=True))
        elif args.command == "daemon":
            BridgeDaemon(coordinator, create_transport(config), args.poll_seconds).run()
        elif args.command == "recover":
            print(json.dumps(coordinator.reconcile(), indent=2, sort_keys=True))
        elif args.command == "ack":
            conversation_id = coordinator.store.acknowledgement_conversation(args.ack_token)
            ok = (
                conversation_id is not None
                and coordinator.store.acknowledge(args.ack_token, conversation_id)
            )
            print(canonical_json({"acknowledged": ok}))
            return 0 if ok else 1
        elif args.command == "status":
            if args.project_id:
                rows = coordinator.store.connection.execute("SELECT * FROM tasks WHERE project_id=? ORDER BY created_at", (args.project_id,))
            else:
                rows = coordinator.store.connection.execute("SELECT * FROM tasks ORDER BY created_at")
            print(json.dumps([dict(row) for row in rows], indent=2, sort_keys=True))
        elif args.command == "rotate-transport":
            session = coordinator.store.rotate_transport(args.conversation_id, args.provider, args.locator)
            print(canonical_json({"session_id": session}))
        elif args.command == "resolve-ambiguous":
            effect = coordinator.store.effect(args.effect_key)
            if coordinator.store.task(effect["task_id"])["state"] != "AMBIGUOUS":
                raise StateError("manual resolution is only valid for AMBIGUOUS tasks")
            obj = strict_json_loads(Path(args.result_file).read_text(encoding="utf-8"))
            result = EffectResult.from_dict(obj)
            message = coordinator.store.complete_effect(result)
            print(canonical_json({"resolved": True, "message_id": message}))
        return 0
    finally:
        coordinator.close()


if __name__ == "__main__":
    raise SystemExit(cli())
