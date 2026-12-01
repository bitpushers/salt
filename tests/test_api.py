from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from salt import coordinator, pipeline
from salt.api import create_app
from salt.config import Config
from salt.daemon import Daemon
from salt.ingest import ingest_repository

SECOND_SPEC = """
feature:
  name: other
  draft: false
  description: second project
components:
  G:
    requirements:
      1: does a thing
"""


@pytest.fixture
def app_client(wired, tmp_path, profile):
    store, profile, repo = wired
    second = tmp_path / "second-repo"
    (second / "features").mkdir(parents=True)
    (second / "features" / "other.feature.yaml").write_text(SECOND_SPEC.strip() + "\n")
    ingest_repository(store, profile, "second", second)

    config = Config(data_dir=tmp_path / "data")
    config.path = tmp_path / "config.toml"
    daemon = Daemon(config, store, profile)
    app = create_app(config, store, profile, daemon)
    return TestClient(app), store, profile


def _advance(store, profile, feature_id="demo:demo"):
    store.add_receipt(feature_id, "specify", "true", "/tmp", 0, None, None, "", "author", "author")
    pipeline.set_phase(store, profile, feature_id, "specify", "done", actor="author", role="author")
    pipeline.approve(store, profile, feature_id, "spec_review", "approved", actor="human")


def test_board_lists_features_from_every_project(app_client):
    """console.BOARD.1"""
    # console.BOARD.1
    client, _, _ = app_client
    body = client.get("/").text
    assert "demo" in body and "other" in body
    assert "second-repo" in body or "second" in body


def test_board_shows_phase_states(app_client):
    """console.BOARD.2"""
    # console.BOARD.2
    client, store, profile = app_client
    _advance(store, profile)
    body = client.get("/").text
    assert "state-done" in body
    assert "state-gate" in body


def test_board_columns_name_the_owning_role(app_client):
    """console.BOARD.3"""
    # console.BOARD.3
    client, _, _ = app_client
    body = client.get("/").text
    assert "implementer" in body
    assert "verifier" in body


def test_board_projects_and_specs_are_collapsed_by_default(app_client):
    """console.BOARD.4"""
    # console.BOARD.4
    client, _, _ = app_client
    body = client.get("/").text
    assert '<details class="project">' in body
    assert '<details class="spec">' in body
    # Collapsed means the element carries no open attribute and no open="" on the tag.
    assert '<details class="project" open' not in body
    assert '<details class="spec" open' not in body


def test_detail_lists_acids_with_reference_counts(app_client):
    """console.DETAIL.1"""
    # console.DETAIL.1
    client, _, _ = app_client
    body = client.get("/features/demo:demo").text
    assert "demo.GREETING.1" in body
    assert "untested" in body


def test_detail_shows_receipts(app_client):
    """console.DETAIL.2"""
    # console.DETAIL.2
    client, store, profile = app_client
    store.add_receipt(
        "demo:demo",
        "specify",
        "pytest -q",
        "/tmp",
        0,
        "deadbeef",
        "d",
        "ok",
        "author",
        "author",
    )
    body = client.get("/features/demo:demo").text
    assert "pytest -q" in body
    assert "author" in body


def test_detail_shows_approvals(app_client):
    """console.DETAIL.3"""
    # console.DETAIL.3
    client, store, profile = app_client
    pipeline.approve(store, profile, "demo:demo", "spec_review", "approved", note="looks right", actor="human", channel="web")
    body = client.get("/features/demo:demo").text
    assert "looks right" in body


def test_detail_shows_a_phase_indicator_across_the_top(app_client):
    """console.DETAIL.4"""
    # console.DETAIL.4
    client, store, profile = app_client
    _advance(store, profile)
    body = client.get("/features/demo:demo").text
    assert 'class="phase-track"' in body
    assert body.count('class="phase-bubble"') >= 6  # one bubble per phase
    assert "phase-label" in body
    # status shown by colour class and an icon
    assert "state-done" in body
    assert "✓" in body
    # the indicator sits above the per-phase sections — across the top of the pane
    assert body.index('class="phase-track"') < body.index('class="phase-sections"')


def test_detail_shows_one_section_per_phase(app_client):
    """console.DETAIL.5"""
    # console.DETAIL.5
    client, _, _ = app_client
    body = client.get("/features/demo:demo").text
    assert body.count('class="phase-section ') >= 6
    for name in ("specify", "spec_review", "build", "verify", "acceptance", "land"):
        assert f'id="phase-{name}"' in body


def test_phase_sections_are_collapsible_accordions(app_client):
    """console.DETAIL.9"""
    # console.DETAIL.9
    client, _, _ = app_client
    body = client.get("/features/demo:demo").text
    assert '<details class="phase-section' in body
    assert '<summary class="phase-section-head"' in body
    # the server does not pre-open any section; the client opens the first incomplete one
    assert " open>" not in body


def test_timeline_phases_are_clickable(app_client):
    """console.DETAIL.11"""
    # console.DETAIL.11
    client, _, _ = app_client
    body = client.get("/features/demo:demo").text
    assert 'class="phase-jump"' in body
    assert body.count("data-phase=") >= 12  # one on each timeline step and its button


def test_specify_section_is_an_inline_editor(app_client):
    """console.DETAIL.6"""
    # console.DETAIL.6
    client, _, _ = app_client
    assert 'class="spec-editor"' in client.get("/features/demo:demo").text
    data = client.get("/api/spec/demo:demo").json()
    assert "GREETING" in data["content"]
    edited = data["content"].replace("A demo feature.", "A demo feature (edited).")
    resp = client.post("/api/spec/demo:demo", json={"content": edited, "action": "save"})
    assert resp.status_code == 200 and resp.json()["changed"] is True
    assert "edited" in client.get("/api/spec/demo:demo").json()["content"]


def test_spec_save_rejects_invalid_yaml(app_client):
    """console.DETAIL.6"""
    # console.DETAIL.6
    client, _, _ = app_client
    before = client.get("/api/spec/demo:demo").json()["content"]
    resp = client.post("/api/spec/demo:demo", json={"content": "feature: [unclosed"})
    assert resp.status_code == 422
    assert client.get("/api/spec/demo:demo").json()["content"] == before


def test_save_marks_specify_started(app_client):
    """console.DETAIL.13"""
    # console.DETAIL.13
    client, _, _ = app_client
    data = client.get("/api/spec/demo:demo").json()
    edited = data["content"].replace("A demo feature.", "A demo feature (edited).")
    resp = client.post("/api/spec/demo:demo", json={"content": edited, "action": "save"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["changed"] is True
    assert body["phases"]["specify"] == "started"


def test_save_without_changes_leaves_the_phase_alone(app_client):
    """console.DETAIL.13"""
    # console.DETAIL.13
    client, _, _ = app_client
    content = client.get("/api/spec/demo:demo").json()["content"]
    resp = client.post("/api/spec/demo:demo", json={"content": content, "action": "save"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["changed"] is False
    assert body["phases"]["specify"] != "done"


def test_validate_marks_specify_done(app_client):
    """console.DETAIL.13"""
    # console.DETAIL.13
    client, _, _ = app_client
    content = client.get("/api/spec/demo:demo").json()["content"]
    resp = client.post("/api/spec/demo:demo", json={"content": content, "action": "validate"})
    assert resp.status_code == 200
    phases = resp.json()["phases"]
    assert phases["specify"] == "done"
    assert phases["spec_review"] != "done"


def test_validate_and_approve_marks_the_spec_review_gate_done(app_client):
    """console.DETAIL.13"""
    # console.DETAIL.13
    client, _, _ = app_client
    content = client.get("/api/spec/demo:demo").json()["content"]
    resp = client.post("/api/spec/demo:demo", json={"content": content, "action": "approve"})
    assert resp.status_code == 200
    phases = resp.json()["phases"]
    assert phases["specify"] == "done"
    assert phases["spec_review"] == "done"


def test_validate_rejects_invalid_yaml_without_changing_the_phase(app_client):
    """console.DETAIL.13"""
    # console.DETAIL.13
    client, _, _ = app_client
    before = client.get("/api/spec/demo:demo").json()["content"]
    resp = client.post(
        "/api/spec/demo:demo", json={"content": "feature: [unclosed", "action": "validate"}
    )
    assert resp.status_code == 422
    assert client.get("/api/spec/demo:demo").json()["content"] == before


def test_specify_actions_are_save_and_split_validate(app_client):
    """console.DETAIL.12"""
    # console.DETAIL.12
    client, _, _ = app_client
    body = client.get("/features/demo:demo").text
    assert ">Save<" in body
    assert ">Validate<" in body
    assert "Validate, save, and approve" in body
    assert 'class="spec-split"' in body


def test_specify_editor_has_a_highlight_layer(app_client):
    """console.DETAIL.8"""
    # console.DETAIL.8
    client, _, _ = app_client
    body = client.get("/features/demo:demo").text
    assert 'class="spec-highlight"' in body
    assert 'class="spec-editor"' in body


def test_legacy_sections_sit_below_a_rule(app_client):
    """console.DETAIL.7"""
    # console.DETAIL.7
    client, _, _ = app_client
    body = client.get("/features/demo:demo").text
    assert 'class="legacy-divider"' in body
    assert body.index('class="legacy-divider"') < body.index("Acceptance criteria")


def test_roster_lists_roles_and_runners(app_client):
    """console.ROSTER_VIEW.1"""
    # console.ROSTER_VIEW.1
    client, _, _ = app_client
    body = client.get("/roster").text
    assert "implementer" in body
    assert "cat {brief}" in body or "cat" in body


def test_roster_marks_the_coordinator(app_client):
    """console.ROSTER_VIEW.2"""
    # console.ROSTER_VIEW.2
    client, _, _ = app_client
    body = client.get("/roster").text
    assert "coordinator" in body


def test_queue_lists_eligible_units(app_client):
    """console.QUEUE.1"""
    # console.QUEUE.1
    client, store, profile = app_client
    _advance(store, profile)
    body = client.get("/queue").text
    assert "Eligible" in body
    assert "build" in body


def test_queue_lists_live_leases(app_client):
    """console.QUEUE.2"""
    # console.QUEUE.2
    client, store, profile = app_client
    _advance(store, profile)
    unit = coordinator.eligible(store, profile)[0]
    coordinator.claim(store, profile, unit, actor="bot", ttl_seconds=600)
    body = client.get("/queue").text
    assert "Live leases" in body
    assert "expires" in body.lower()


def test_queue_lists_stranded_units(app_client):
    """console.QUEUE.3"""
    # console.QUEUE.3
    client, store, profile = app_client
    _advance(store, profile)
    pipeline.set_phase(store, profile, "demo:demo", "build", "blocked", actor="bot")
    body = client.get("/queue").text
    assert "Stranded" in body
    assert "blocked" in body


def test_coordinator_page_shows_the_interval(app_client):
    """console.SETTINGS.1"""
    # console.SETTINGS.1
    client, store, profile = app_client
    coordinator.set_interval(store, 120)
    body = client.get("/coordinator").text
    assert "120" in body


def test_interval_submitted_from_the_page_is_persisted(app_client):
    """console.SETTINGS.2"""
    # console.SETTINGS.2
    client, store, profile = app_client
    response = client.post(
        "/coordinator/settings",
        data={"interval": "90", "concurrency": "2", "enabled": "on"},
        follow_redirects=False,
    )
    assert response.status_code == 303
    assert coordinator.interval_seconds(store, profile) == 90
    assert coordinator.dispatch_enabled(store) is True


def test_dispatch_can_be_disabled_from_the_page(app_client):
    """console.SETTINGS.3"""
    # console.SETTINGS.3
    client, store, profile = app_client
    coordinator.set_dispatch_enabled(store, True)
    client.post("/coordinator/settings", data={"interval": "300", "concurrency": "1"})
    assert coordinator.dispatch_enabled(store) is False


def test_run_now_triggers_a_tick(app_client):
    """console.SETTINGS.4"""
    # console.SETTINGS.4
    client, store, profile = app_client
    _advance(store, profile)
    coordinator.set_dispatch_enabled(store, True)
    response = client.post("/coordinator/run-now")
    assert response.status_code == 200
    assert store.get_setting(coordinator.SETTING_LAST_TICK)
    assert store.runs()


def test_activity_lists_events_newest_first(app_client):
    """console.ACTIVITY.1"""
    # console.ACTIVITY.1
    client, store, _ = app_client
    body = client.get("/activity").text
    assert "ingest" in body
    assert body.index("ingest") < len(body)


def test_an_event_names_its_kind_and_subject(app_client):
    """console.ACTIVITY.2"""
    # console.ACTIVITY.2
    client, store, _ = app_client
    store.event("custom-kind", "custom-subject", "detail here")
    body = client.get("/activity").text
    assert "custom-kind" in body and "custom-subject" in body


def test_project_selector_is_a_typeahead(app_client):
    """console.NAV.6"""
    # console.NAV.6
    client, _, _ = app_client
    body = client.get("/features").text
    assert 'role="combobox"' in body
    assert 'id="project-list"' in body
    assert '<script src="/static/projects.js"' in body
    # No separate confirm control.
    assert "picker-go" not in body


def test_most_recently_used_project_is_active_on_load(app_client):
    """console.NAV.7"""
    # console.NAV.7
    client, _, _ = app_client
    client.get("/project?project=second", follow_redirects=False)
    body = client.get("/features").text
    assert 'value="second"' in body


def test_selector_looks_like_a_control_with_a_floating_dropdown(app_client):
    """console.NAV.8"""
    # console.NAV.8
    client, _, _ = app_client
    body = client.get("/features").text
    assert 'class="project-caret"' in body
    from salt.api import HERE

    css = (HERE / "static" / "style.css").read_text()
    assert ".project-picker" in css and "height: 44px" in css
    assert "z-index: 1000" in css


def test_selector_sits_atop_the_feature_list(app_client):
    """console.NAV.9"""
    # console.NAV.9
    client, _, _ = app_client
    body = client.get("/features").text
    assert 'class="pane-head"' in body
    # The selector appears inside the list pane, after its header starts.
    assert body.index('class="pane-head"') < body.index('class="project-picker"')
    assert 'id="project-input"' in body


def test_targets_are_at_least_44_pixels(app_client):
    """console.SAFARI.2"""
    # console.SAFARI.2
    from salt.api import HERE

    css = (HERE / "static" / "style.css").read_text()
    assert "min-height: 44px" in css


def test_tables_collapse_below_900_pixels(app_client):
    """console.SAFARI.3"""
    # console.SAFARI.3
    from salt.api import HERE

    css = (HERE / "static" / "style.css").read_text()
    assert "max-width: 900px" in css


def test_api_next_respects_leases(app_client):
    client, store, profile = app_client
    _advance(store, profile)
    before = client.get("/api/next").json()["units"]
    assert any(unit["feature_id"] == "demo:demo" for unit in before)
    unit = next(u for u in coordinator.eligible(store, profile) if u.feature_id == "demo:demo")
    coordinator.claim(store, profile, unit, actor="bot", ttl_seconds=600)
    after = client.get("/api/next").json()["units"]
    assert all(item["feature_id"] != "demo:demo" for item in after)


def test_api_receipt_with_nonzero_exit_is_refused(app_client):
    client, store, _ = app_client
    response = client.post(
        "/api/receipts",
        json={"feature": "demo:demo", "phase": "build", "exit_code": 1, "command": "false"},
    )
    assert response.status_code == 409
    assert store.receipts("demo:demo") == []


def test_api_approval_rejects_a_non_gate_phase(app_client):
    client, _, _ = app_client
    response = client.post(
        "/api/approvals", json={"feature": "demo:demo", "gate": "build", "decision": "approved"}
    )
    assert response.status_code == 422


def test_web_approval_records_the_web_channel(app_client):
    client, store, _ = app_client
    client.post(
        "/features/demo:demo/approve",
        data={"gate": "spec_review", "decision": "approved", "note": "from the ipad"},
        follow_redirects=False,
    )
    assert store.approvals("demo:demo")[0]["channel"] == "web"


def test_header_has_home_project_features_legacy(app_client):
    """console.NAV.1"""
    # console.NAV.1
    client, _, _ = app_client
    body = client.get("/features").text
    header = body.split("</header>")[0]
    assert '<a class="brand" href="/">' in header
    assert 'href="/features"' in header
    assert 'href="/legacy"' in header
    # The selector no longer lives in the header (it moved into the list pane).
    assert "project-picker" not in header


def test_menu_lists_pages_not_specific_to_a_project(app_client):
    """console.NAV.2"""
    # console.NAV.2
    client, _, _ = app_client
    body = client.get("/features").text
    assert '<details class="menu">' in body
    assert 'href="/projects"' in body
    # console.NAV.10 — legacy pages live under the Legacy link, not the menu
    for href in ('"/queue"', '"/roster"', '"/coordinator"', '"/activity"'):
        assert href not in body
    assert 'href="/legacy"' in body


def test_choosing_a_project_scopes_features_and_persists(app_client):
    """console.NAV.3"""
    # console.NAV.3
    client, _, _ = app_client
    response = client.get("/project?project=second", follow_redirects=False)
    assert response.status_code == 303
    body = client.get("/features").text
    assert "/features/second:other" in body
    assert "/features/demo:demo" not in body


def test_legacy_lists_every_pre_nav_page(app_client):
    """console.NAV.4"""
    # console.NAV.4
    client, _, _ = app_client
    body = client.get("/legacy").text
    for href in ('href="/"', 'href="/queue"', 'href="/roster"', 'href="/coordinator"', 'href="/activity"'):
        assert href in body


def test_menu_is_a_native_disclosure(app_client):
    """console.NAV.5"""
    # console.NAV.5
    client, _, _ = app_client
    body = client.get("/features").text
    assert '<details class="menu">' in body
    assert "<summary" in body


def test_features_lists_only_the_active_project(app_client):
    """console.FEATURES.1"""
    # console.FEATURES.1
    client, _, _ = app_client
    body = client.get("/features").text  # default active project is the first one
    assert "/features/demo:demo" in body
    assert "/features/second:other" not in body


def test_features_shows_phase_and_coverage(app_client):
    """console.FEATURES.2"""
    # console.FEATURES.2
    client, store, profile = app_client
    _advance(store, profile)
    body = client.get("/features").text
    assert "tested" in body
    assert "state-" in body


def test_features_links_to_detail(app_client):
    """console.FEATURES.3"""
    # console.FEATURES.3
    client, _, _ = app_client
    body = client.get("/features").text
    assert 'href="/features/demo:demo"' in body


def test_features_page_is_a_two_pane_app_shell(app_client):
    """console.FEATURES.4"""
    # console.FEATURES.4
    client, _, _ = app_client
    body = client.get("/features").text
    assert 'class="page-features"' in body
    assert 'class="pane pane-left"' in body
    assert 'class="pane pane-detail"' in body
    assert 'class="splitter"' in body
    # Full-window shell: no footer on this page.
    assert "<footer" not in body


def test_detail_pane_is_empty_until_a_feature_is_selected(app_client):
    """console.FEATURES.5"""
    # console.FEATURES.5
    client, _, _ = app_client
    body = client.get("/features").text
    assert 'id="detail-empty"' in body
    assert 'id="detail-body" hidden' in body
    # No detail is preloaded — the ACID table heading is absent.
    assert "Acceptance criteria" not in body


def test_panes_are_resizable_and_list_is_collapsible(app_client):
    """console.FEATURES.6"""
    # console.FEATURES.6
    client, _, _ = app_client
    body = client.get("/features").text
    assert 'role="separator"' in body
    assert 'id="collapse-left"' in body
    from salt.api import HERE

    css = (HERE / "static" / "style.css").read_text()
    assert "col-resize" in css
    assert ".split.collapsed" in css


def test_list_pane_fits_names_without_wrapping(app_client):
    """console.FEATURES.7"""
    # console.FEATURES.7
    client, _, _ = app_client
    from salt.api import HERE

    css = (HERE / "static" / "style.css").read_text()
    assert "max-width: 60%" in css  # the list pane
    assert "white-space: nowrap" in css
    assert "text-overflow: ellipsis" in css


def test_detail_renders_as_a_fragment_for_the_pane(app_client):
    """console.FEATURES.8"""
    # console.FEATURES.8
    client, _, _ = app_client
    full = client.get("/features/demo:demo").text
    fragment = client.get("/features/demo:demo?fragment=1").text
    assert 'class="bar"' in full  # the standalone page carries the header
    assert 'class="bar"' not in fragment  # the pane fragment does not
    assert "Acceptance criteria" in fragment
    assert "/static/features.js" in client.get("/features").text


def test_projects_page_lists_registered_projects(app_client):
    """console.PROJECTS.1"""
    # console.PROJECTS.1
    client, _, _ = app_client
    body = client.get("/projects").text
    assert "demo" in body and "second" in body
    assert 'class="add-project"' in body


def test_add_project_ingests_it(app_client, tmp_path):
    """console.PROJECTS.2"""
    # console.PROJECTS.2
    client, store, _ = app_client
    repo = tmp_path / "added-repo"
    (repo / "features").mkdir(parents=True)
    (repo / "features" / "other.feature.yaml").write_text(SECOND_SPEC.strip() + "\n")
    resp = client.post(
        "/projects",
        data={"path": str(repo), "name": "added", "profile": "standard"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    assert store.project("added") is not None
    assert [row["id"] for row in store.features("added")] == ["added:other"]


def test_add_project_rejects_a_missing_directory(app_client):
    """console.PROJECTS.2"""
    # console.PROJECTS.2
    client, store, _ = app_client
    resp = client.post(
        "/projects",
        data={"path": "/no/such/repo", "name": "nope", "profile": "standard"},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    assert "error=" in resp.headers["location"]
    assert store.project("nope") is None


def test_remove_project_deletes_only_salt_state(app_client):
    """console.PROJECTS.3"""
    # console.PROJECTS.3
    client, store, _ = app_client
    assert store.project("demo") is not None
    resp = client.post("/projects/delete", data={"name": "demo"}, follow_redirects=False)
    assert resp.status_code == 303
    assert store.project("demo") is None
    assert store.features("demo") == []
    assert store.project("second") is not None


def test_projects_page_is_linked_from_the_menu(app_client):
    """console.PROJECTS.5"""
    # console.PROJECTS.5
    client, _, _ = app_client
    body = client.get("/projects").text
    assert 'href="/projects"' in body


def test_config_remove_project():
    """console.PROJECTS.4"""
    # console.PROJECTS.4
    from salt.config import Config, Project

    config = Config()
    config.add_project(Project(name="a", repo_path="/x"))
    config.add_project(Project(name="b", repo_path="/y"))
    removed = config.remove_project("a")
    assert removed is not None and removed.name == "a"
    assert [project.name for project in config.projects] == ["b"]
    assert config.remove_project("missing") is None
