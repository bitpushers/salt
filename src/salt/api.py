"""The HTTP console and the JSON API.

console.BOARD.* — the board, grouped by project.
console.DETAIL.* — one feature in full.
console.QUEUE.* — eligibility, leases, strands.
console.SETTINGS.* — cadence and dispatch controls.
console.ACTIVITY.* — the event feed.
"""

from __future__ import annotations

import contextlib
import hashlib
from pathlib import Path
from typing import Any
from urllib.parse import quote

import yaml
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import config as config_mod
from . import coordinator, pipeline
from . import ingest as ingest_mod
from .config import Config
from .daemon import Daemon
from .receipts import git_sha
from .store import Store

HERE = Path(__file__).parent
templates = Jinja2Templates(directory=str(HERE / "templates"))


def create_app(
    config: Config, store: Store, profile: pipeline.Profile, daemon: Daemon | None = None
) -> FastAPI:
    app = FastAPI(title="Salt", docs_url=None, redoc_url=None)
    app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")

    def profile_for(project: str | None) -> pipeline.Profile:
        if not project:
            return profile
        row = store.project(project)
        name = row["profile"] if row else profile.name
        try:
            return pipeline.load_profile(name)
        except pipeline.ProfileError:
            return profile

    def active_project(request: Request) -> str:
        """console.NAV.3 — the chosen project persists via a cookie."""
        projects = store.projects()
        names = [p["name"] for p in projects]
        chosen = request.cookies.get("salt_project")
        if chosen is not None and chosen in names:
            return chosen
        return names[0] if names else ""

    def context(request: Request, page: str, **extra: Any) -> dict:
        return {
            "request": request,
            "page": page,
            "profile": profile,
            "projects": store.projects(),
            "project_names": [row["name"] for row in store.projects()],
            "active_project": active_project(request),
            "dispatch_enabled": coordinator.dispatch_enabled(store),
            "interval": coordinator.interval_seconds(store, profile),
            **extra,
        }

    def board_rows() -> list[dict]:
        rows = []
        for feature in store.features():
            states = store.phase_states(feature["id"])
            cells = []
            for name in profile.phase_names:
                definition = profile.phase(name)
                row = states.get(name)
                state = row["state"] if row else "pending"
                if definition and definition.gate and state != "done":
                    state = "gate"
                cells.append(
                    {
                        "name": name,
                        "state": state,
                        "owner": definition.owner if definition else "",
                    }
                )
            rows.append(
                {
                    "feature": feature,
                    "cells": cells,
                    "coverage": pipeline.acid_coverage(store, feature["id"]),
                }
            )
        return rows

    def _friendly(ts: str | None) -> str:
        """ISO-8601 in, something a human reads out."""
        if not ts:
            return "never"
        return ts.replace("T", " ").replace("+00:00", " UTC")

    # -- pages ------------------------------------------------------------
    @app.get("/", response_class=HTMLResponse)
    # console.BOARD.1
    # console.BOARD.2
    def board(request: Request) -> HTMLResponse:
        """console.BOARD.1 / .2 / .3"""
        return templates.TemplateResponse(
            request, "board.html", context(request, "board", rows=board_rows())
        )

    @app.get("/project")
    # console.NAV.3
    def choose_project(project: str = "") -> RedirectResponse:
        """console.NAV.3 — set the active project and send the user to Features."""
        response = RedirectResponse(url="/features", status_code=303)
        if any(row["name"] == project for row in store.projects()):
            response.set_cookie(
                "salt_project", project, max_age=60 * 60 * 24 * 365, httponly=True, samesite="lax"
            )
        return response

    @app.get("/projects", response_class=HTMLResponse)
    # console.PROJECTS.1
    def projects_page(request: Request, notice: str = "", error: str = "") -> HTMLResponse:
        """console.PROJECTS.1 — every registered project, with its repository and size.

        Lists the union of projects in the database and in the config file, so a project
        that was registered but never ingested is still visible and removable.
        """
        rows = []
        seen = set()
        for row in store.projects():
            seen.add(row["name"])
            rows.append(
                {
                    "name": row["name"],
                    "repo_path": row["repo_path"],
                    "profile": row["profile"],
                    "features": len(store.features(row["name"])),
                    "ingested": True,
                }
            )
        for project in config.projects:
            if project.name in seen:
                continue
            rows.append(
                {
                    "name": project.name,
                    "repo_path": project.repo_path,
                    "profile": project.profile,
                    "features": 0,
                    "ingested": False,
                }
            )
        rows.sort(key=lambda item: item["name"])
        return templates.TemplateResponse(
            request,
            "projects.html",
            context(
                request,
                "projects",
                rows=rows,
                notice=notice,
                error=error,
                project_count=len(rows),
            ),
        )

    @app.post("/projects")
    # console.PROJECTS.2
    def add_project(
        path: str = Form(...),
        name: str = Form(""),
        profile_name: str = Form("standard", alias="profile"),
    ) -> RedirectResponse:
        """console.PROJECTS.2 — add a project by path, then ingest it."""
        repo = Path(path).expanduser()
        if not repo.is_dir():
            return RedirectResponse(
                url="/projects?error=" + quote(f"not a directory: {repo}"), status_code=303
            )
        resolved = repo.resolve()
        project_name = name.strip() or resolved.name
        if store.project(project_name) is not None:
            return RedirectResponse(
                url="/projects?error="
                + quote(f"a project named {project_name!r} already exists"),
                status_code=303,
            )
        try:
            profile_def = pipeline.load_profile(profile_name)
        except pipeline.ProfileError:
            return RedirectResponse(
                url="/projects?error=" + quote(f"unknown profile {profile_name!r}"),
                status_code=303,
            )
        ingest_mod.ingest_repository(store, profile_def, project_name, str(resolved))
        config.add_project(
            config_mod.Project(name=project_name, repo_path=str(resolved), profile=profile_name)
        )
        with contextlib.suppress(OSError):
            config_mod.save(config)
        return RedirectResponse(
            url="/projects?notice=" + quote(f"added {project_name}"), status_code=303
        )

    @app.post("/projects/delete")
    # console.PROJECTS.3
    def remove_project(name: str = Form(...)) -> RedirectResponse:
        """console.PROJECTS.3 — remove a project's Salt state; never its files."""
        in_db = store.project(name) is not None
        in_config = config.project(name) is not None
        if not in_db and not in_config:
            return RedirectResponse(
                url="/projects?error=" + quote(f"no project named {name!r}"), status_code=303
            )
        removed = store.delete_project(name) if in_db else 0
        config.remove_project(name)
        with contextlib.suppress(OSError):
            config_mod.save(config)
        detail = f"{removed} feature(s)" if in_db else "not ingested"
        return RedirectResponse(
            url="/projects?notice=" + quote(f"removed {name} ({detail})"), status_code=303
        )

    @app.get("/features", response_class=HTMLResponse)
    # console.NAV.1
    # console.FEATURES.1
    # console.FEATURES.2
    # console.FEATURES.3
    def features_page(request: Request) -> HTMLResponse:
        """console.FEATURES.1 / .2 / .3"""
        active = active_project(request)
        rows = [row for row in board_rows() if row["feature"]["project"] == active]
        return templates.TemplateResponse(
            request, "features.html", context(request, "features", rows=rows, active=active)
        )

    @app.get("/legacy", response_class=HTMLResponse)
    # console.NAV.4
    def legacy(request: Request) -> HTMLResponse:
        """console.NAV.4 — the pages that predate the navigation rework."""
        return templates.TemplateResponse(request, "legacy.html", context(request, "legacy"))

    @app.get("/features/{feature_id:path}", response_class=HTMLResponse)
    # console.DETAIL.1
    # console.DETAIL.2
    # console.DETAIL.3
    def feature_detail(request: Request, feature_id: str) -> HTMLResponse:
        """console.DETAIL.1 / .2 / .3"""
        feature = store.find_feature(feature_id)
        if feature is None:
            raise HTTPException(status_code=404, detail="no such feature")
        acids = store.acids(feature["id"])
        counts = store.ref_counts(feature["id"])
        states = store.phase_states(feature["id"])
        phases = []
        # console.DETAIL.4 — the indicator conveys status by colour and icon.
        phase_icons = {
            "pending": "○",
            "started": "▶",
            "blocked": "✕",
            "done": "✓",
            "gate": "⚑",
        }
        for name in profile.phase_names:
            definition = profile.phase(name)
            row = states.get(name)
            state = row["state"] if row else "pending"
            if definition and definition.gate and state != "done":
                state = "gate"
            phases.append(
                {
                    "name": name,
                    "state": state,
                    "gate": bool(definition and definition.gate),
                    "icon": phase_icons.get(state, "○"),
                }
            )
        runs = [
            row
            for row in store.runs(200)
            if row["feature_id"] == feature["id"]
        ]
        # console.FEATURES.8 — the pane fetches this detail as a fragment.
        template = "_detail.html" if request.query_params.get("fragment") else "feature.html"
        return templates.TemplateResponse(
            request,
            template,
            context(
                request,
                "board",
                feature=feature,
                acids=acids,
                counts=counts,
                phases=phases,
                receipts=store.receipts(feature["id"]),
                approvals=store.approvals(feature["id"]),
                runs=runs,
                coverage=pipeline.acid_coverage(store, feature["id"]),
            ),
        )

    @app.get("/roster", response_class=HTMLResponse)
    # console.ROSTER_VIEW.1
    # console.ROSTER_VIEW.2
    def roster(request: Request) -> HTMLResponse:
        """console.ROSTER_VIEW.1 / .2"""
        load = {
            role.name: store.running_count(role.name) for role in profile.roles
        }
        owners = {}
        for phase in profile.phases:
            owners.setdefault(phase.owner, []).append(phase.name)
        return templates.TemplateResponse(
            request,
            "roster.html",
            context(request, "roster", load=load, owners=owners, threshold=coordinator.STRAND_THRESHOLD),
        )

    @app.get("/queue", response_class=HTMLResponse)
    # console.QUEUE.1
    # console.QUEUE.2
    # console.QUEUE.3
    def queue(request: Request) -> HTMLResponse:
        """console.QUEUE.1 / .2 / .3"""
        return templates.TemplateResponse(
            request,
            "queue.html",
            context(
                request,
                "queue",
                eligible=coordinator.eligible(store, profile),
                waiting=coordinator.waiting(store, profile),
                claims=store.live_claims(),
                stranded=coordinator.stranded(store, profile),
            ),
        )

    @app.get("/coordinator", response_class=HTMLResponse)
    # console.SETTINGS.1
    def coordinator_page(request: Request) -> HTMLResponse:
        """console.SETTINGS.1"""
        return templates.TemplateResponse(
            request,
            "coordinator.html",
            context(
                request,
                "coordinator",
                last_tick=store.get_setting(coordinator.SETTING_LAST_TICK),
                last_tick_friendly=_friendly(store.get_setting(coordinator.SETTING_LAST_TICK)),
                saved=request.query_params.get("saved") == "1",
                concurrency=coordinator.concurrency(store, profile),
                runs=store.runs(20),
                result=None,
            ),
        )

    @app.post("/coordinator/settings")
    # console.SETTINGS.2
    # console.SETTINGS.3
    def save_settings(
        interval: int = Form(...), concurrency: int = Form(1), enabled: str = Form("off")
    ) -> RedirectResponse:
        """console.SETTINGS.2 / .3"""
        coordinator.set_interval(store, interval)
        coordinator.set_concurrency(store, concurrency)
        coordinator.set_dispatch_enabled(store, enabled == "on")
        store.event(
            "setting",
            "coordinator",
            f"interval={interval}s concurrency={concurrency} enabled={enabled == 'on'}",
        )
        return RedirectResponse(url="/coordinator?saved=1", status_code=303)

    @app.post("/coordinator/run-now", response_class=HTMLResponse)
    # console.SETTINGS.4
    def run_now(request: Request) -> HTMLResponse:
        """console.SETTINGS.4"""
        result = daemon.tick() if daemon else {"error": "no coordinator in this process"}
        return templates.TemplateResponse(
            request,
            "coordinator.html",
            context(
                request,
                "coordinator",
                last_tick=store.get_setting(coordinator.SETTING_LAST_TICK),
                last_tick_friendly=_friendly(store.get_setting(coordinator.SETTING_LAST_TICK)),
                saved=False,
                concurrency=coordinator.concurrency(store, profile),
                runs=store.runs(20),
                result=result,
            ),
        )

    @app.post("/features/{feature_id:path}/approve")
    def approve_from_web(
        feature_id: str,
        gate: str = Form(...),
        decision: str = Form("approved"),
        note: str = Form(""),
    ) -> RedirectResponse:
        """pipeline.GATE.2 — the channel is recorded as web."""
        feature = store.find_feature(feature_id)
        if feature is None:
            raise HTTPException(status_code=404, detail="no such feature")
        pipeline.approve(
            store,
            profile_for(feature["project"]),
            feature["id"],
            gate,
            decision,
            note=note,
            actor="human",
            channel="web",
        )
        return RedirectResponse(url=f"/features/{feature['id']}", status_code=303)

    @app.get("/activity", response_class=HTMLResponse)
    # console.ACTIVITY.1
    # console.ACTIVITY.2
    def activity(request: Request) -> HTMLResponse:
        """console.ACTIVITY.1 / .2"""
        return templates.TemplateResponse(
            request, "activity.html", context(request, "activity", events=store.events(300))
        )

    # -- JSON API ---------------------------------------------------------
    @app.get("/health")
    def health() -> dict:
        return {"ok": True, "projects": len(store.projects())}

    # -- spec source (the inline editor) ----------------------------------
    def _spec_path(feature: Any) -> Path:
        project = store.project(feature["project"])
        if project is None:
            raise HTTPException(status_code=404, detail="no such project")
        repo = Path(project["repo_path"]).resolve()
        path = (repo / feature["file_path"]).resolve()
        if path != repo and repo not in path.parents:
            raise HTTPException(status_code=400, detail="spec path escapes the repository")
        return path

    def _phase_states(feature_id: str) -> dict[str, str]:
        return {name: row["state"] for name, row in store.phase_states(feature_id).items()}

    @app.get("/api/spec/{feature_id:path}")
    # console.DETAIL.6
    def api_get_spec(feature_id: str) -> dict:
        feature = store.find_feature(feature_id)
        if feature is None:
            raise HTTPException(status_code=404, detail="no such feature")
        path = _spec_path(feature)
        return {"feature": feature["id"], "path": str(path), "content": path.read_text()}

    @app.post("/api/spec/{feature_id:path}")
    # console.DETAIL.12 / console.DETAIL.13
    def api_save_spec(feature_id: str, payload: dict) -> dict:
        """Save / validate / validate-and-approve a feature's spec.

        console.DETAIL.13 — save marks `specify` started (only if the text changed);
        a successful validation marks it done (backed by a real receipt); approving as
        well also marks the `spec_review` gate done.
        """
        feature = store.find_feature(feature_id)
        if feature is None:
            raise HTTPException(status_code=404, detail="no such feature")
        action = str(payload.get("action", "save"))
        if action not in {"save", "validate", "approve"}:
            raise HTTPException(status_code=400, detail=f"unknown action {action!r}")
        content = str(payload.get("content", ""))
        try:
            data = yaml.safe_load(content)
        except yaml.YAMLError as exc:
            raise HTTPException(status_code=422, detail=f"invalid YAML: {exc}") from exc
        if not isinstance(data, dict) or "feature" not in data:
            raise HTTPException(
                status_code=422, detail="spec must be a mapping with a 'feature' key"
            )

        path = _spec_path(feature)
        before = path.read_text() if path.exists() else ""
        changed = content != before
        path.write_text(content)

        project = store.project(feature["project"])
        if project is None:
            raise HTTPException(status_code=404, detail="no such project")
        profile = profile_for(feature["project"])
        repo = str(project["repo_path"])

        # Path 1: save only — persist the draft, mark the spec in progress.
        if action == "save":
            if changed:
                try:
                    pipeline.set_phase(
                        store,
                        profile,
                        feature["id"],
                        "specify",
                        "started",
                        actor="web",
                        role="author",
                        channel="web",
                    )
                except pipeline.TransitionError as exc:
                    raise HTTPException(status_code=400, detail=str(exc)) from exc
            return {
                "action": action,
                "changed": changed,
                "phases": _phase_states(feature["id"]),
            }

        # Paths 2 and 3: validate (and optionally approve). The validator is the
        # same ingest the CLI runs; a passing run is recorded as a receipt.
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        sha = git_sha(repo)
        try:
            summary = ingest_mod.ingest_repository(store, profile, feature["project"], repo)
        except Exception as exc:
            store.add_receipt(
                feature["id"],
                "specify",
                "salt ingest .",
                repo,
                1,
                sha,
                digest,
                str(exc)[:2000],
                "web",
                "author",
            )
            raise HTTPException(status_code=422, detail=f"validation failed: {exc}") from exc

        tail = (
            f"{summary['features']} feature(s), {summary['acids']} ACID(s), "
            f"{summary['refs']} reference(s)"
        )
        store.add_receipt(
            feature["id"], "specify", "salt ingest .", repo, 0, sha, digest, tail, "web", "author"
        )
        try:
            pipeline.set_phase(
                store,
                profile,
                feature["id"],
                "specify",
                "done",
                actor="web",
                role="author",
                channel="web",
            )
            if action == "approve":
                pipeline.approve(
                    store,
                    profile,
                    feature["id"],
                    "spec_review",
                    "approved",
                    note="",
                    actor="web",
                    channel="web",
                )
        except pipeline.TransitionError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        return {
            "action": action,
            "changed": changed,
            "receipt": tail,
            "phases": _phase_states(feature["id"]),
        }

    @app.get("/api/projects")
    def api_projects() -> dict:
        return {
            "projects": [
                {"name": row["name"], "repo_path": row["repo_path"], "profile": row["profile"]}
                for row in store.projects()
            ]
        }

    @app.get("/api/features")
    def api_features(project: str | None = None, phase: str | None = None) -> dict:
        out = []
        for feature in store.features(project):
            states = store.phase_states(feature["id"])
            current = None
            for name in profile.phase_names:
                state = states[name]["state"] if name in states else "pending"
                if state != "done":
                    current = name
                    break
            if phase and current != phase:
                continue
            out.append(
                {
                    "id": feature["id"],
                    "project": feature["project"],
                    "name": feature["name"],
                    "draft": bool(feature["draft"]),
                    "phase": current,
                    "coverage": pipeline.acid_coverage(store, feature["id"]),
                }
            )
        return {"features": out}

    @app.get("/api/features/{feature_id:path}")
    def api_feature(feature_id: str) -> dict:
        feature = store.find_feature(feature_id)
        if feature is None:
            raise HTTPException(status_code=404, detail="no such feature")
        counts = store.ref_counts(feature["id"])
        return {
            "id": feature["id"],
            "name": feature["name"],
            "project": feature["project"],
            "spec": feature["file_path"],
            "content_hash": feature["content_hash"],
            "acids": [
                {
                    "id": acid["id"],
                    "group": acid["grp"],
                    "num": acid["num"],
                    "text": acid["text"],
                    "state": acid["state"],
                    "refs": counts.get(acid["id"], {}),
                }
                for acid in store.acids(feature["id"])
            ],
            "phases": {
                name: (row["state"] if row else "pending")
                for name, row in store.phase_states(feature["id"]).items()
            },
            "receipts": [dict(row) for row in store.receipts(feature["id"])],
            "approvals": [dict(row) for row in store.approvals(feature["id"])],
        }

    @app.get("/api/roles")
    def api_roles() -> dict:
        return {
            "roles": [
                {
                    "name": role.name,
                    "runner": role.runner,
                    "coordinator": role.coordinator,
                    "running": store.running_count(role.name),
                }
                for role in profile.roles
            ],
            "phases": [
                {"name": phase.name, "owner": phase.owner, "gate": phase.gate}
                for phase in profile.phases
            ],
        }

    @app.get("/api/next")
    def api_next(as_role: str | None = None) -> dict:
        units = coordinator.eligible(store, profile)
        if as_role:
            units = [unit for unit in units if unit.role == as_role]
        return {
            "units": [
                {
                    "feature_id": unit.feature_id,
                    "project": unit.project,
                    "phase": unit.phase,
                    "role": unit.role,
                }
                for unit in units
            ]
        }

    @app.post("/api/claims")
    def api_claim(payload: dict) -> JSONResponse:
        feature = store.find_feature(str(payload.get("feature", "")))
        if feature is None:
            raise HTTPException(status_code=404, detail="no such feature")
        phase = str(payload.get("phase", ""))
        role = payload.get("role")
        actor = str(payload.get("actor", "api"))
        definition = profile.phase(phase)
        if definition is None:
            raise HTTPException(status_code=422, detail="unknown phase")
        if role and definition.owner != role:
            raise HTTPException(status_code=403, detail="role does not own that phase")
        unit = coordinator.Unit(
            feature_id=feature["id"],
            project=feature["project"],
            feature_name=feature["name"],
            phase=phase,
            role=definition.owner,
        )
        try:
            claim_id = coordinator.claim(
                store, profile, unit, actor=actor, ttl_seconds=int(payload.get("ttl", 1800))
            )
        except pipeline.TransitionError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return JSONResponse({"claim": claim_id}, status_code=201)

    @app.delete("/api/claims/{claim_id}")
    def api_release(claim_id: int) -> dict:
        store.release_claim(claim_id)
        store.event("claim", f"claim:{claim_id}", "released")
        return {"released": claim_id}

    @app.post("/api/receipts")
    def api_receipt(payload: dict) -> JSONResponse:
        """pipeline.RECEIPT.3 — a non-zero exit is refused, not recorded as done."""
        feature = store.find_feature(str(payload.get("feature", "")))
        if feature is None:
            raise HTTPException(status_code=404, detail="no such feature")
        phase = str(payload.get("phase", ""))
        exit_code = int(payload.get("exit_code", 1))
        if exit_code != 0:
            raise HTTPException(
                status_code=409, detail="a non-zero exit cannot satisfy a phase"
            )
        store.add_receipt(
            feature["id"],
            phase,
            str(payload.get("command", "")),
            payload.get("cwd"),
            exit_code,
            payload.get("sha"),
            payload.get("digest"),
            payload.get("output_tail"),
            str(payload.get("actor", "api")),
            payload.get("role"),
        )
        store.event("receipt", f"{feature['id']}/{phase}", f"exit 0 from {payload.get('actor', 'api')}")
        return JSONResponse({"recorded": True}, status_code=201)

    @app.post("/api/approvals")
    def api_approval(payload: dict) -> dict:
        feature = store.find_feature(str(payload.get("feature", "")))
        if feature is None:
            raise HTTPException(status_code=404, detail="no such feature")
        gate = str(payload.get("gate", ""))
        definition = profile.phase(gate)
        if definition is None or not definition.gate:
            raise HTTPException(status_code=422, detail="not a gate phase")
        pipeline.approve(
            store,
            profile,
            feature["id"],
            gate,
            str(payload.get("decision", "approved")),
            note=str(payload.get("note", "")),
            actor=str(payload.get("actor", "api")),
            channel=str(payload.get("channel", "cli")),
        )
        return {"recorded": True}

    @app.post("/api/ingest")
    def api_ingest(payload: dict) -> dict:
        project = str(payload.get("project", ""))
        row = store.project(project)
        if row is None:
            raise HTTPException(status_code=404, detail="no such project")
        return ingest_mod.ingest_repository(store, profile, project, row["repo_path"])

    @app.get("/api/runs")
    def api_runs() -> dict:
        return {"runs": [dict(row) for row in store.runs(50)]}

    @app.get("/api/events")
    def api_events(since: str | None = None) -> dict:
        return {"events": [dict(row) for row in store.events(200, since)]}

    @app.get("/api/coordinator")
    def api_coordinator() -> dict:
        return {
            "interval_seconds": coordinator.interval_seconds(store, profile),
            "concurrency": coordinator.concurrency(store, profile),
            "enabled": coordinator.dispatch_enabled(store),
            "last_tick": store.get_setting(coordinator.SETTING_LAST_TICK),
        }

    @app.put("/api/coordinator")
    def api_coordinator_set(payload: dict) -> dict:
        if "interval_seconds" in payload:
            coordinator.set_interval(store, int(payload["interval_seconds"]))
        if "concurrency" in payload:
            coordinator.set_concurrency(store, int(payload["concurrency"]))
        if "enabled" in payload:
            coordinator.set_dispatch_enabled(store, bool(payload["enabled"]))
        return api_coordinator()

    @app.post("/api/coordinator/run-now")
    def api_run_now() -> dict:
        if daemon is None:
            raise HTTPException(status_code=503, detail="no coordinator in this process")
        return daemon.tick()

    return app
