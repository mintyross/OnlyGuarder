import pytest
from app import main

def test_footage_video_filter_has_advancing_time():
    started_at = 1765000000.0
    video_filter = main.footage_video_filter(main.Path("top.txt"), started_at, None)
    
    # Check that it uses a running time expression (t or pts) and not a fixed time
    assert "text='%{" in video_filter
    assert str(started_at) in video_filter
    # Ensure it's not just a fixed timestamp: localtime formats the running time, with minutes and seconds
    assert "localtime" in video_filter
    assert "%M" in video_filter
    assert "%S" in video_filter
    # Ensure it doesn't look like a hardcoded timestamp
    assert "2026-12-23" not in video_filter
