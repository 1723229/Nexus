"""The data volume remembers which SECRET_KEY it was written under, and the API will not start under another."""

import threading

import pytest

from src.modules.model.rotation import CHECK_FILE, SecretKeyChangedError, fingerprint, verify_secret_key

KEY = "a-secret-key-of-at-least-thirty-two-bytes"
OTHER = "another-secret-key-of-at-least-32-bytes"


def test_the_fingerprint_tells_two_keys_apart_and_shows_neither():
    assert fingerprint(KEY) == fingerprint(KEY)
    assert fingerprint(KEY) != fingerprint(OTHER)
    assert KEY not in fingerprint(KEY)


def test_the_first_start_records_the_key_and_later_starts_accept_it(tmp_path):
    assert verify_secret_key(str(tmp_path), KEY) == "recorded"
    assert verify_secret_key(str(tmp_path), KEY) == "ok"
    assert (tmp_path / CHECK_FILE).read_text() == fingerprint(KEY)


def test_a_different_key_is_refused_and_the_record_is_left_alone(tmp_path):
    verify_secret_key(str(tmp_path), KEY)

    with pytest.raises(SecretKeyChangedError) as refused:
        verify_secret_key(str(tmp_path), OTHER)

    assert (tmp_path / CHECK_FILE).read_text() == fingerprint(KEY)
    assert "rotate_secret_key.py" in str(refused.value)
    assert KEY not in str(refused.value) and OTHER not in str(refused.value)


def test_there_is_nothing_to_check_without_a_volume(tmp_path):
    assert verify_secret_key(str(tmp_path / "missing"), KEY) == "skipped"
    assert not (tmp_path / "missing").exists()


def test_the_record_is_private_to_the_api_user(tmp_path):
    verify_secret_key(str(tmp_path), KEY)

    assert (tmp_path / CHECK_FILE).stat().st_mode & 0o077 == 0


def test_no_temporary_file_is_left_behind(tmp_path):
    verify_secret_key(str(tmp_path), KEY)
    verify_secret_key(str(tmp_path), KEY)

    assert [entry.name for entry in tmp_path.iterdir()] == [CHECK_FILE]


def test_processes_starting_together_all_accept_the_same_key(tmp_path):
    """Each caller stages under a name of its own: containers sharing a volume all run as pid 1."""
    outcomes: list[str] = []
    start = threading.Barrier(12)

    def boot() -> None:
        start.wait()
        outcomes.append(verify_secret_key(str(tmp_path), KEY))

    threads = [threading.Thread(target=boot) for _ in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert sorted(set(outcomes)) == ["ok", "recorded"]
    assert outcomes.count("recorded") == 1


def test_a_start_that_can_only_read_the_volume_still_checks_the_key(tmp_path):
    """Once the record exists the check needs no write access: the volume may be read-only to the API."""
    verify_secret_key(str(tmp_path), KEY)
    tmp_path.chmod(0o500)
    try:
        assert verify_secret_key(str(tmp_path), KEY) == "ok"
        with pytest.raises(SecretKeyChangedError):
            verify_secret_key(str(tmp_path), OTHER)
    finally:
        tmp_path.chmod(0o700)
