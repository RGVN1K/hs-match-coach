

def test_a_wrong_folder_is_an_error_not_a_small_answer(tmp_path, monkeypatch):
    import pytest
    from hscoach import dataset, race_study
    from hscoach.sources import replay_files
    (tmp_path / "data" / "saved").mkdir(parents=True)
    (tmp_path / "data" / "saved" / "a.zip").write_bytes(b"")
    (tmp_path / "data" / "matches.csv").write_text("precious", encoding="utf-8")
    for run in (race_study.run, dataset.build):
        with pytest.raises(FileNotFoundError, match="no folder"):
            run(tmp_path / "<your folder>", tmp_path / "data")
    assert (tmp_path / "data" / "matches.csv").read_text(encoding="utf-8") == "precious"
    # Left out, the usual place is used.
    usual = tmp_path / "HearthstoneDeckTracker" / "Replays"
    usual.mkdir(parents=True)
    (usual / "x.hdtreplay").write_bytes(b"")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert [f.name for f in replay_files(None, tmp_path / "data")] == ["x.hdtreplay", "a.zip"]
    with pytest.raises(FileNotFoundError, match="Yours seems to be"):
        replay_files(tmp_path / "nowhere")
