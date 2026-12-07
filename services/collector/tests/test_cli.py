from collector.cli import main


def test_bad_config_exits_2(tmp_path, capsys):
    p = tmp_path / "c.toml"
    p.write_text('api_url = "http://x"\n')
    assert main(["once", "-c", str(p)]) == 2
    err = capsys.readouterr().err
    assert "COLLECTOR_CONFIG_INVALID" in err and "https" in err
