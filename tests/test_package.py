"""Package metadata tests."""

import video_ad_director


def test_package_version() -> None:
    """Ensure package version is exposed cleanly."""
    assert video_ad_director.__version__ == "0.1.0"
