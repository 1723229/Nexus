"""A kernel lock can prove a managed Linux owner exited before its lease expires."""

import json
import os
import subprocess
import sys

import pytest
from nexus.agent_server import conversation_lease as leases

pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="managed Linux sandbox")


def test_crashed_owner_can_be_replaced_but_a_live_owner_cannot(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_SANDBOX_LOCAL_LEASE", "1")
    source = """
from pathlib import Path
import sys, time
from nexus.agent_server.conversation_lease import ConversationLease
lease = ConversationLease(conversation_dir=Path(sys.argv[1]), owner_instance_id="first", ttl_seconds=300)
print(lease.claim().generation, flush=True)
time.sleep(60)
"""
    proc = subprocess.Popen(
        [sys.executable, "-c", source, str(tmp_path)], stdout=subprocess.PIPE, text=True
    )
    try:
        assert proc.stdout is not None and proc.stdout.readline().strip() == "1"
        # Separate sandbox PID namespaces must never infer liveness from each other's PIDs.
        monkeypatch.setattr(leases, "_current_host", lambda: "replacement-container")
        second = leases.ConversationLease(
            conversation_dir=tmp_path, owner_instance_id="second"
        )
        with pytest.raises(leases.ConversationLeaseHeldError):
            second.claim()
        proc.kill()
        proc.wait(timeout=10)
        assert second.claim() == leases.LeaseClaim(generation=2, takeover=True)
        second.renew(2)
        # An obsolete release must not drop the new owner's kernel lock.
        second.release(1)
        with pytest.raises(leases.ConversationLeaseHeldError):
            leases.ConversationLease(
                conversation_dir=tmp_path, owner_instance_id="third"
            ).claim()
        second.release(2)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=10)


@pytest.mark.parametrize("marker", [None, "other-kernel-or-directory"])
def test_legacy_or_foreign_leases_keep_the_ttl(tmp_path, monkeypatch, marker):
    monkeypatch.setenv("NEXUS_SANDBOX_LOCAL_LEASE", "1")
    lease = leases.ConversationLease(conversation_dir=tmp_path, owner_instance_id="new")
    stored = {
        "owner_instance_id": "old",
        "generation": 8,
        "expires_at": 1e12,
        "owner_host": "foreign",
        "owner_pid": os.getpid(),
    }
    if marker is not None:
        stored["owner_directory_lock"] = marker
    (tmp_path / leases.LEASE_FILE_NAME).write_text(json.dumps(stored))
    with pytest.raises(leases.ConversationLeaseHeldError):
        lease.claim()


def test_standalone_engine_keeps_the_original_lease(tmp_path, monkeypatch):
    monkeypatch.delenv("NEXUS_SANDBOX_LOCAL_LEASE", raising=False)
    owner = leases.ConversationLease(
        conversation_dir=tmp_path, owner_instance_id="standalone"
    )
    owner.claim()
    owner.renew(1)
    assert "owner_directory_lock" not in json.loads(
        (tmp_path / leases.LEASE_FILE_NAME).read_text()
    )
    owner.release(1)


def test_expired_lease_still_fences_a_paused_holder(tmp_path, monkeypatch):
    monkeypatch.setenv("NEXUS_SANDBOX_LOCAL_LEASE", "1")
    first = leases.ConversationLease(
        conversation_dir=tmp_path, owner_instance_id="first", ttl_seconds=45
    )
    second = leases.ConversationLease(
        conversation_dir=tmp_path, owner_instance_id="second"
    )
    monkeypatch.setattr(leases.time, "time", lambda: 100.0)
    first.claim()
    monkeypatch.setattr(leases.time, "time", lambda: 146.0)
    assert second.claim() == leases.LeaseClaim(generation=2, takeover=True)
    with pytest.raises(leases.ConversationOwnershipLostError):
        with first.guarded_write(1):
            pytest.fail("stale writer reached the event log")
    first.release(1)
    second.renew(2)
    second.release(2)
