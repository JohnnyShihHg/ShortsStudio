"""Project store, portable open/create, media fingerprinting, relocation, and .lock."""

from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

import psutil

from shorts_studio import __version__
from shorts_studio.core.artifacts import ArtifactStore, atomic_write_json, read_json
from shorts_studio.core.schemas import (
    MediaAsset,
    ProjectV1,
    RootRef,
    SeriesRef,
    SeriesV1,
    StageState,
    WorkflowRef,
    WorkflowV1,
    parse_schema,
)
from shorts_studio.core.settings import (
    AppSettings,
    load_settings,
    resolve_data_dir,
    resolve_projects_dir,
    safe_join,
    save_settings,
    validate_relative_path,
)

if TYPE_CHECKING:
    from shorts_studio.core.commands.bus import CommandBus

_HEAD_TAIL_BYTES = 65536
_FP_SIZE_RE = re.compile(r"^size:(\d+)\+head64k:([0-9a-f]+)\+tail64k:([0-9a-f]+)$")


class ProjectError(Exception):
    """Base project storage error."""


class ProjectLockedError(ProjectError):
    """Raised when another active process holds the project's advisory .lock."""


def compute_fingerprint(file_path: Path) -> str:
    """Compute content fingerprint `size + head64k_sha1 + tail64k_sha1` (ignores mtime)."""
    size = file_path.stat().st_size
    with file_path.open("rb") as fh:
        head = fh.read(_HEAD_TAIL_BYTES)
        if size > _HEAD_TAIL_BYTES:
            fh.seek(max(0, size - _HEAD_TAIL_BYTES))
            tail = fh.read(_HEAD_TAIL_BYTES)
        else:
            tail = head
    head_sha1 = hashlib.sha1(head).hexdigest()
    tail_sha1 = hashlib.sha1(tail).hexdigest()
    return f"size:{size}+head64k:{head_sha1}+tail64k:{tail_sha1}"


def _parse_fingerprint_size(fingerprint: str | None) -> int | None:
    if not fingerprint:
        return None
    m = _FP_SIZE_RE.match(fingerprint)
    return int(m.group(1)) if m else None


def prefer_clean_master(master_path: Path) -> Path:
    """Prefer clean sibling master when given a `-LOGO` variant in the same directory."""
    resolved = master_path.resolve()
    stem = resolved.stem
    if stem.upper().endswith("-LOGO"):
        clean_stem = stem[:-5]
        for candidate in (
            resolved.with_name(f"{clean_stem}{resolved.suffix}"),
            resolved.with_name(f"{clean_stem}{resolved.suffix.lower()}"),
        ):
            if candidate.is_file():
                return candidate.resolve()
    return resolved


def _extract_title_tokens(name: str) -> list[str]:
    clean = re.sub(r"[-_](?:LOGO|shorts?|ep\d+|預告|OK|AI).*$", "", name, flags=re.IGNORECASE)
    clean = re.sub(r"[-_][\u4e00-\u9fff]{2,4}$", "", clean)
    tokens = [t for t in re.split(r"[\s\-_（）()《》\[\]【】]+", clean) if len(t) >= 2]
    if clean and clean not in tokens:
        tokens.insert(0, clean)
    return tokens


def find_candidate_script_docx(
    master_path: Path,
    media_roots: dict[str, str] | None = None,
) -> Path | None:
    """Auto-discover matching `.docx` script next to master or under `01 腳本` folders."""
    resolved = master_path.resolve()
    tokens = _extract_title_tokens(resolved.stem)

    def _score_docx(doc_path: Path) -> int:
        haystack = f"{doc_path.parent.name}/{doc_path.stem}"
        score = 0
        for tok in tokens:
            if tok in haystack:
                score += len(tok) * 2
        return score

    # 1. Sibling .docx in same directory
    same_dir_docs = [
        p for p in resolved.parent.glob("*.docx") if p.is_file() and not p.name.startswith("~$")
    ]
    if same_dir_docs:
        same_dir_docs.sort(key=_score_docx, reverse=True)
        return same_dir_docs[0].resolve()

    # 2. Search `01 腳本` directories in parent chain or configured media_roots
    search_roots: list[Path] = []
    for ancestor in (resolved.parent.parent, resolved.parent.parent.parent):
        scripts_dir = ancestor / "01 腳本"
        if scripts_dir.is_dir():
            search_roots.append(scripts_dir)
    if media_roots:
        for root_str in media_roots.values():
            root_path = Path(root_str)
            scripts_dir = root_path / "01 腳本"
            if scripts_dir.is_dir() and scripts_dir not in search_roots:
                search_roots.append(scripts_dir)

    candidates: list[tuple[int, Path]] = []
    for sroot in search_roots:
        for doc in sroot.rglob("*.docx"):
            if doc.is_file() and not doc.name.startswith("~$"):
                sc = _score_docx(doc)
                if sc > 0:
                    candidates.append((sc, doc.resolve()))

    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1]


def _is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        if not psutil.pid_exists(pid):
            return False
        proc = psutil.Process(pid)
        return proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE
    except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
        return False


class ProjectLock:
    """Advisory `.lock` file protecting single-writer access to a project directory."""

    def __init__(self, project_dir: Path) -> None:
        self.project_dir = project_dir.resolve()
        self.lock_path = self.project_dir / ".lock"
        self.lock_id = uuid.uuid4().hex
        self._acquired = False

    def acquire(self) -> None:
        if self._acquired:
            return
        if self.lock_path.is_file():
            try:
                existing = json.loads(self.lock_path.read_text(encoding="utf-8"))
                holder_pid = int(existing.get("pid", -1))
                holder_host = str(existing.get("host", ""))
            except (ValueError, OSError, json.JSONDecodeError):
                holder_pid = -1
                holder_host = ""

            same_host = not holder_host or holder_host == socket.gethostname()
            if holder_pid > 0 and same_host and _is_pid_alive(holder_pid):
                raise ProjectLockedError(
                    f"專案正由另一個程序使用中 (PID {holder_pid})：{self.project_dir}"
                )

        payload = {
            "pid": os.getpid(),
            "lock_id": self.lock_id,
            "host": socket.gethostname(),
            "created_at": datetime.now(UTC).isoformat(),
        }
        atomic_write_json(self.lock_path, payload)
        self._acquired = True

    def release(self) -> None:
        if not self._acquired:
            return
        try:
            if self.lock_path.is_file():
                current = json.loads(self.lock_path.read_text(encoding="utf-8"))
                if current.get("lock_id") == self.lock_id:
                    self.lock_path.unlink(missing_ok=True)
        except (ValueError, OSError, json.JSONDecodeError):
            pass
        finally:
            self._acquired = False


class ProjectContext:
    """Open handle to a Shorts Studio project, its artifacts, settings, and lock."""

    def __init__(
        self,
        *,
        project_dir: Path,
        project: ProjectV1,
        settings: AppSettings,
        lock: ProjectLock | None = None,
        relocated_media: list[dict[str, str]] | None = None,
        unresolved_media: list[str] | None = None,
    ) -> None:
        self.project_dir = project_dir.resolve()
        self.project = project
        self.settings = settings
        self._lock = lock
        self.artifacts = ArtifactStore(self.project_dir)
        self.events_path = self.project_dir / "events.jsonl"
        self.relocated_media = relocated_media or []
        self.unresolved_media = unresolved_media or []
        self._command_bus: CommandBus | None = None
        self._workflow_cache: WorkflowV1 | None = None
        self._series_cache: SeriesV1 | None = None

    @property
    def artifact_store(self) -> ArtifactStore:
        return self.artifacts

    @property
    def media_roots(self) -> dict[str, str]:
        return self.settings.media_roots

    @property
    def command_bus(self) -> CommandBus:
        if self._command_bus is None:
            from shorts_studio.core.commands.bus import CommandBus

            self._command_bus = CommandBus()
        return self._command_bus

    @property
    def workflow(self) -> WorkflowV1 | None:
        if self._workflow_cache is None:
            try:
                from shorts_studio.workflow.loader import load_workflow

                self._workflow_cache = load_workflow(self.project.workflow.id)
            except Exception:
                return None
        return self._workflow_cache

    @property
    def series(self) -> SeriesV1 | None:
        if self._series_cache is None:
            try:
                from shorts_studio.workflow.loader import load_series

                self._series_cache = load_series(self.project.series.id)
            except Exception:
                return None
        return self._series_cache

    def ensure_dirs(self) -> None:
        for rel in (
            "artifacts/script",
            "artifacts/narration",
            "artifacts/voiceover",
            "artifacts/timeline",
            "index/sheets",
            "audio",
            "proxy",
            "inbox",
            "assets",
            "exports/missing_shots",
        ):
            (self.project_dir / rel).mkdir(parents=True, exist_ok=True)
        if not self.events_path.exists():
            self.events_path.touch()

    def save_project(self) -> None:
        raw = self.project.model_dump(by_alias=True, exclude_none=True, mode="json")
        parse_schema(raw, "project", version=1)
        atomic_write_json(self.project_dir / "project.json", raw)

    def resolve_root_path(self, root_id: str, rel_path: str) -> Path:
        validate_relative_path(rel_path)
        if root_id == "project":
            return safe_join(self.project_dir, rel_path)
        root_str = self.settings.media_roots.get(root_id)
        if not root_str:
            raise FileNotFoundError(f"未設定媒體根目錄：{root_id}")
        return safe_join(Path(root_str), rel_path)

    def resolve_media_path(self, asset_id: str) -> Path:
        for asset in self.project.media:
            if asset.asset_id == asset_id:
                return self.resolve_root_path(asset.root, asset.path)
        raise FileNotFoundError(f"找不到素材 ID：{asset_id}")

    def close(self) -> None:
        if self._lock is not None:
            self._lock.release()

    def __enter__(self) -> ProjectContext:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()


def _match_root_and_rel(
    target_path: Path,
    media_roots: dict[str, str],
    project_dir: Path | None = None,
) -> tuple[str, str]:
    resolved = target_path.resolve()
    if project_dir is not None:
        proj_res = project_dir.resolve()
        if resolved.is_relative_to(proj_res):
            return "project", resolved.relative_to(proj_res).as_posix()

    for root_id, root_str in media_roots.items():
        root_res = Path(root_str).resolve()
        if resolved.is_relative_to(root_res):
            rel = resolved.relative_to(root_res).as_posix()
            validate_relative_path(rel)
            return root_id, rel

    # Fallback: store parent folder as an ad-hoc root entry or project-relative
    raise ProjectError(f"檔案不在任何已設定的媒體根目錄內：{resolved}")


def _relocate_asset_in_root(asset: MediaAsset, root_dir: Path) -> str | None:
    if not root_dir.is_dir():
        return None
    target_name = Path(asset.path).name
    expected_fp = asset.fingerprint
    expected_size = _parse_fingerprint_size(expected_fp)

    # Pass 1: exact filename match across subdirectories
    for candidate in root_dir.rglob(target_name):
        if not candidate.is_file():
            continue
        if expected_fp:
            if expected_size is not None and candidate.stat().st_size != expected_size:
                continue
            if compute_fingerprint(candidate) != expected_fp:
                continue
        return candidate.resolve().relative_to(root_dir.resolve()).as_posix()

    # Pass 2: fingerprint size + hash match even if renamed
    if expected_fp and expected_size is not None:
        suffix = Path(asset.path).suffix.lower()
        for candidate in root_dir.rglob(f"*{suffix}" if suffix else "*"):
            if not candidate.is_file():
                continue
            try:
                if candidate.stat().st_size != expected_size:
                    continue
                if compute_fingerprint(candidate) == expected_fp:
                    return candidate.resolve().relative_to(root_dir.resolve()).as_posix()
            except OSError:
                continue
    return None


class ProjectStore:
    """Create, list, and open portable Shorts Studio projects."""

    def __init__(
        self,
        *,
        data_dir: Path | None = None,
        app_root: Path | None = None,
    ) -> None:
        self.app_root = app_root
        self.data_dir = data_dir if data_dir is not None else resolve_data_dir(app_root)
        self.settings = load_settings(self.data_dir)
        self.projects_dir = resolve_projects_dir(
            self.settings, app_root=app_root, data_dir=self.data_dir
        )

    def refresh_settings(self) -> None:
        self.settings = load_settings(self.data_dir)
        self.projects_dir = resolve_projects_dir(
            self.settings, app_root=self.app_root, data_dir=self.data_dir
        )

    def list_projects(self) -> list[dict[str, Any]]:
        if not self.projects_dir.is_dir():
            return []
        items: list[dict[str, Any]] = []
        for entry in sorted(self.projects_dir.iterdir()):
            proj_file = entry / "project.json"
            if entry.is_dir() and proj_file.is_file():
                try:
                    raw = read_json(proj_file)
                    items.append(
                        {
                            "id": raw.get("id", entry.name),
                            "title": raw.get("title", entry.name),
                            "path": str(entry.resolve()),
                            "stages": raw.get("stages", {}),
                        }
                    )
                except Exception:
                    continue
        return items

    def create_project(
        self,
        *,
        master_path: Path | str,
        script_docx_path: Path | str | None = None,
        title: str | None = None,
        project_dir: Path | str | None = None,
        workflow_id: str = "ai-story-short-v1",
        series_id: str = "ebc-ai-story",
        created_by: str | None = None,
    ) -> ProjectContext:
        self.refresh_settings()
        master_in = Path(master_path).resolve()
        if not master_in.is_file():
            raise FileNotFoundError(f"找不到母帶影片：{master_in}")

        chosen_master = prefer_clean_master(master_in)
        proj_title = title or re.sub(r"[-_]LOGO$", "", chosen_master.stem, flags=re.IGNORECASE)

        if project_dir is not None:
            target_dir = Path(project_dir).resolve()
        else:
            date_tag = datetime.now().strftime("%Y%m%d")
            safe_name = re.sub(r'[<>:"/\\|?*]+', "_", proj_title).strip() or "short"
            target_dir = (self.projects_dir / f"{date_tag}-{safe_name}").resolve()
            if target_dir.exists():
                target_dir = (
                    self.projects_dir / f"{date_tag}-{safe_name}-{uuid.uuid4().hex[:6]}"
                ).resolve()

        target_dir.mkdir(parents=True, exist_ok=True)
        lock = ProjectLock(target_dir)
        lock.acquire()

        try:
            settings_dirty = False
            try:
                m_root, m_rel = _match_root_and_rel(
                    chosen_master, self.settings.media_roots, target_dir
                )
            except ProjectError:
                # Register parent folder deterministically if outside configured media_roots
                root_id = (
                    f"local_{hashlib.sha1(str(chosen_master.parent).encode()).hexdigest()[:8]}"
                )
                self.settings.media_roots[root_id] = str(chosen_master.parent)
                settings_dirty = True
                m_root = root_id
                m_rel = chosen_master.name
                validate_relative_path(m_rel)

            fingerprint = compute_fingerprint(chosen_master)
            media_assets = [
                MediaAsset(
                    asset_id="m1",
                    root=m_root,
                    path=m_rel,
                    kind="master",
                    origin="master",
                    fingerprint=fingerprint,
                )
            ]

            sources: dict[str, RootRef] | None = None
            docx_candidate: Path | None = None
            if script_docx_path is not None:
                p = Path(script_docx_path).resolve()
                if not p.is_file():
                    raise FileNotFoundError(f"找不到劇本 docx：{p}")
                docx_candidate = p
            else:
                docx_candidate = find_candidate_script_docx(
                    chosen_master, self.settings.media_roots
                )

            if docx_candidate is not None:
                try:
                    s_root, s_rel = _match_root_and_rel(
                        docx_candidate, self.settings.media_roots, target_dir
                    )
                except ProjectError:
                    s_root = (
                        f"local_{hashlib.sha1(str(docx_candidate.parent).encode()).hexdigest()[:8]}"
                    )
                    self.settings.media_roots[s_root] = str(docx_candidate.parent)
                    settings_dirty = True
                    s_rel = docx_candidate.name
                    validate_relative_path(s_rel)
                sources = {"script_docx": RootRef(root=s_root, path=s_rel)}

            if settings_dirty:
                save_settings(self.settings, data_dir=self.data_dir)

            user_tag = created_by or (
                f"{os.environ.get('USERNAME', 'editor')}@{socket.gethostname()}"
            )
            proj_id = f"prj_{datetime.now(UTC).strftime('%Y%m%d')}_{uuid.uuid4().hex[:6]}"
            project = ProjectV1.model_validate(
                {
                    "schema": "project.v1",
                    "id": proj_id,
                    "title": proj_title,
                    "workflow": WorkflowRef(id=workflow_id, version=1).model_dump(mode="json"),
                    "series": SeriesRef(id=series_id, version=1).model_dump(mode="json"),
                    "media": [m.model_dump(mode="json", exclude_none=True) for m in media_assets],
                    "sources": (
                        {k: v.model_dump(mode="json") for k, v in sources.items()}
                        if sources
                        else None
                    ),
                    "stages": {
                        "narrate": StageState(state="active").model_dump(mode="json"),
                        "voice": StageState(state="pending").model_dump(mode="json"),
                        "arrange": StageState(state="pending").model_dump(mode="json"),
                        "deliver": StageState(state="pending").model_dump(mode="json"),
                    },
                    "created_by": user_tag,
                    "app_version": __version__,
                }
            )
            ctx = ProjectContext(
                project_dir=target_dir,
                project=project,
                settings=self.settings,
                lock=lock,
            )
            ctx.ensure_dirs()
            ctx.save_project()
            return ctx
        except Exception:
            lock.release()
            raise

    def open_project(
        self,
        project_dir: Path | str,
        *,
        acquire_lock: bool = True,
    ) -> ProjectContext:
        self.refresh_settings()
        target_dir = Path(project_dir).resolve()
        proj_file = target_dir / "project.json"
        if not proj_file.is_file():
            raise FileNotFoundError(f"找不到專案設定檔：{proj_file}")

        lock: ProjectLock | None = None
        if acquire_lock:
            lock = ProjectLock(target_dir)
            lock.acquire()

        try:
            raw = read_json(proj_file)
            # parse_schema validates JSON schema + Pydantic relative-path traversal rules
            parsed = parse_schema(raw, "project", version=1)
            assert isinstance(parsed, ProjectV1)

            relocated: list[dict[str, str]] = []
            unresolved: list[str] = []
            mutated = False

            for asset in parsed.media:
                if asset.root == "project":
                    candidate = safe_join(target_dir, asset.path)
                    if not candidate.is_file():
                        unresolved.append(asset.asset_id)
                    continue

                root_str = self.settings.media_roots.get(asset.root)
                if not root_str:
                    unresolved.append(asset.asset_id)
                    continue

                root_path = Path(root_str)
                candidate = safe_join(root_path, asset.path)
                if candidate.is_file():
                    if not asset.fingerprint:
                        asset.fingerprint = compute_fingerprint(candidate)
                        mutated = True
                    continue

                new_rel = _relocate_asset_in_root(asset, root_path)
                if new_rel is not None:
                    validate_relative_path(new_rel)
                    old_rel = asset.path
                    asset.path = new_rel
                    relocated.append({"asset_id": asset.asset_id, "from": old_rel, "to": new_rel})
                    mutated = True
                else:
                    unresolved.append(asset.asset_id)

            ctx = ProjectContext(
                project_dir=target_dir,
                project=parsed,
                settings=self.settings,
                lock=lock,
                relocated_media=relocated,
                unresolved_media=unresolved,
            )
            ctx.ensure_dirs()
            if mutated and acquire_lock:
                ctx.save_project()
            return ctx
        except Exception:
            if lock is not None:
                lock.release()
            raise
