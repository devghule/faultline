import faultline_investigator


def test_package_exposes_version() -> None:
    assert faultline_investigator.__version__ == "0.0.0"
