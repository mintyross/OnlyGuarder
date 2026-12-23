import subprocess
import os

def test_ffmpeg_overlay():
    # Test if 't' or 'pts' works with localtime in drawtext
    # ffmpeg -f lavfi -i testsrc=duration=2:size=640x480:rate=10 -vf "drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf:text='%{t\:localtime\:1765000000\:%H\:%M\:%S}':x=10:y=10" -y out.mp4
    
    # We don't have a font file path we can rely on.
    # The current code in main.py looks for:
    # FOOTAGE_FONT_CANDIDATES = (Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),)
    
    # Let's try running a command without fontfile (it might use a default).
    cmd = [
        "ffmpeg", "-y", "-loglevel", "error",
        "-f", "lavfi", "-i", "testsrc=duration=2:size=640x480:rate=1",
        "-vf", "drawtext=text='%{t\:localtime\:1765000000\:%H\:%M\:%S}':x=10:y=10:fontsize=24",
        "out.mp4"
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        print(f"Error: {result.stderr}")
    else:
        print("Success")

if __name__ == "__main__":
    test_ffmpeg_overlay()
