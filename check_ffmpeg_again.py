import subprocess
# Let's try testing the expression with ffmpeg if possible.
# Actually, I don't need ffmpeg for this, I just need to see if the filter syntax seems correct.
# Wait, I do need to test if it *works*.
# If I can't run ffmpeg, I can't test.

# Let's try to find if ffmpeg is anywhere.
import shutil
print(shutil.which("ffmpeg"))
